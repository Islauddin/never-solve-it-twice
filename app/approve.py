"""Approval page: run the agents on a ticket, review the proposal, approve or correct it.

    streamlit run app/approve.py

Nothing reaches Meko's memory until you decide. Running the agents costs about $0.005-0.01 per ticket.
"""
import json
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

import httpx
import streamlit as st
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from meko_client import Meko  # noqa: E402
from orchestrator import FIXES, Desk, now, ticket_text  # noqa: E402
from pipeline_sim import render  # noqa: E402
from store import Store  # noqa: E402

load_dotenv(ROOT / ".env")
TICKETS = [json.loads(line) for line in (ROOT / "data/tickets/tickets.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
st.set_page_config(page_title="Never Solve It Twice: approvals", layout="wide")
store = Store()


def md(text):
    """Agent and Meko text often holds amounts like $1.92M; unescaped, Streamlit renders $...$ as LaTeX."""
    return str(text).replace("$", "\\$")


def decision_trace(datapack_id, conv, message_id):
    r = httpx.get(f"https://api.mekodata.ai/api/v1/datapacks/{datapack_id}/conversations/{conv}/messages/{message_id}/decision-trace",
                  headers={"Authorization": f"Bearer {os.environ['MEKO_API_KEY']}", "User-Agent": "never-solve-it-twice/0.1"}, timeout=30)
    return r.json().get("data", {}).get("decision_trace") if r.status_code == 200 else {"status": r.status_code, "body": r.text[:300]}


@st.cache_data(ttl=600, show_spinner=False)
def meko_datapacks():
    """id -> name of the datapacks that still exist in Meko, so deleted ones stay out of the picker."""
    packs = Meko(agent_id="approval_page", datapack_id=None).call("datapack_list", conversation_id=uuid.uuid4().hex)
    return {p["datapack_id"]: p["datapack_name"] for p in packs}


# Sidebar: which datapack the desk works in. Eval datapacks hold the fixes learned during that evaluation. The one with
# the most fixes agents can still recall comes first: a promoted fix leaves recall (docs/architecture.md, section 8).
names = meko_datapacks()
packs = sorted((r for r in store.query("""SELECT r.datapack_id, MAX(r.started_at) AS last_run, COUNT(f.fix_id) AS fixes,
                                          COALESCE(SUM(f.promoted), 0) AS promoted
                                          FROM runs r LEFT JOIN fixes f ON f.run_id = r.run_id
                                          WHERE r.arm = 'full' AND r.datapack_id IS NOT NULL GROUP BY r.datapack_id""")
                if r["datapack_id"] in names), key=lambda r: (r["fixes"] - r["promoted"], r["last_run"]), reverse=True)
datapacks = {f"{names[r['datapack_id']]}: {r['fixes'] - r['promoted']} fixes agents can recall"
             + (f", {r['promoted']} promoted" if r["promoted"] else ""): r["datapack_id"] for r in packs}
with st.sidebar:
    st.header("Desk")
    if not datapacks:
        st.error("No evaluation datapack yet: run eval/run.py first.")
        st.stop()
    datapack_id = datapacks[st.selectbox("Datapack", list(datapacks))]
    st.caption("A live session learns fixes as LIVE…-ids next to the evaluation's FIX-ids.")
    learned = store.query("SELECT f.fix_id, f.learned_by, f.times_reused, f.promoted FROM fixes f JOIN runs r ON r.run_id = f.run_id "
                          "WHERE r.datapack_id = ? ORDER BY f.fix_id", (datapack_id,))
    st.subheader(f"Known fixes ({len(learned)})")
    st.dataframe(learned, hide_index=True, width="stretch")

st.title("Never Solve It Twice: review desk")
st.caption("Agents search Meko before solving and propose a fix. Only what you approve, or the fix you write, is saved to shared memory.")

choice = st.selectbox("Ticket", TICKETS, format_func=lambda t: f"{t['ticket_id']} · {t['subject']} ({t['reporter']})")
st.code(ticket_text(choice), language=None, wrap_lines=True)

if st.button("Run the agents", type="primary"):
    run_id = f"live-{datetime.now(timezone.utc):%Y%m%d}"
    store.upsert("runs", {"run_id": run_id, "arm": "full", "datapack_id": datapack_id, "model": "claude-haiku-5-5",
                          "ticket_ids": "live", "started_at": now()})
    desk = Desk("full", run_id, store, Meko(agent_id="triage", datapack_id=datapack_id),
                fix_prefix=f"LIVE{datetime.now(timezone.utc):%H%M%S}")
    with st.spinner("Searching Meko, triaging, diagnosing with the pipeline tools…"):
        st.session_state.case, st.session_state.desk, st.session_state.result = desk.propose(choice), desk, None

case = st.session_state.get("case")
if case and case["ticket"]["ticket_id"] == choice["ticket_id"]:
    prop, tri, usage = case["proposal"], case["triage"], case["usage"]
    m = st.columns(5)
    m[0].metric("Route", case["route"])
    m[1].metric("Tool steps", case["steps"])
    m[2].metric("LLM calls", usage.llm_calls)
    m[3].metric("Seconds", f"{case['wall_ms'] / 1000:.0f}")
    m[4].metric("Cost", f"${usage.cost_usd:.4f}")

    left, right = st.columns(2)
    with left:
        st.subheader("What Meko returned")
        memory = case["search"].get("results", {}).get("memory", [])
        fixes = [x for x in memory if (x.get("metadata") or {}).get("fix_id")]
        st.write(f"Match quality **{case['search'].get('match_quality')}**, {len(fixes)} known fix(es), "
                 f"{len(case['search'].get('results', {}).get('knowledge_base', []))} runbook chunk(s), "
                 f"{len(case['search'].get('results', {}).get('conversation', {}).get('hits', []))} earlier ticket(s).")
        for x in fixes:
            st.markdown(f"- **{x['metadata']['fix_id']}**, learned by `{x['agent_id']}` (score {x['score']:.2f})")
        st.subheader("Triage")
        st.write(f"Family **{tri['family']}**, severity {tri['severity']}, route **{tri['route']}**")
        st.caption(tri["signature"])
    with right:
        st.subheader(f"Proposal by {case['handler']}")
        if prop["reused_fix_id"]:
            src = case["reused"]
            st.success(f"Reuses **{prop['reused_fix_id']}**" + (f", learned by `{src['learned_by']}`" if src else " (not found in this datapack)"))
        st.markdown(f"**Root cause.** {md(prop['root_cause'])}")
        st.markdown("**Actions**\n" + "\n".join(f"1. {md(a)}" for a in prop["actions"]))
        with st.expander("Evidence and lesson"):
            st.markdown("\n".join(f"- {md(e)}" for e in prop["evidence"]))
            st.markdown(f"**Lesson for next time.** {md(prop['lesson'])}")
        if prop["escalate_to"]:
            st.warning(f"Escalate to: {prop['escalate_to']}")
        st.caption(f"Confidence {prop['confidence']}. Reply to reporter: {prop['reply_to_reporter']}")

    st.divider()
    if st.session_state.get("result") is None:
        st.subheader("Your decision")
        with st.expander("Reference fix from the synthetic dataset (demo aid; the agents never see it)"):
            params = dict(choice["params"], ds_nodash=choice["params"]["ds"].replace("-", ""))
            st.write(render(FIXES[choice["fix_key"]]["human_note"], params))
        with st.form("decision"):
            decision = st.radio("Decision", ["approved", "rejected", "escalated"], horizontal=True,
                                format_func={"approved": "Approve as proposed", "rejected": "Reject and give the right fix",
                                             "escalated": "Escalated: record what the other team did"}.get)
            human_fix = st.text_area("Your fix (required unless you approve)")
            note = st.text_input("Note")
            if st.form_submit_button("Submit decision", type="primary"):
                if decision != "approved" and not human_fix.strip():
                    st.error("Write the fix the desk should learn.")
                else:
                    desk = st.session_state.desk
                    fix_id = desk.decide(case, decision, human_fix.strip() or None, "on-call engineer (approval page)", note)
                    st.session_state.result = {"decision": decision, "fix_id": fix_id, "message_id": desk.last_message_id}
                    st.rerun()
    else:
        res = st.session_state.result
        reused = res["decision"] == "approved" and prop["reused_fix_id"] and res["fix_id"] == prop["reused_fix_id"]
        st.success(f"{res['decision'].capitalize()}. " + (f"Reuse of {res['fix_id']} counted; no new memory written."
                   if reused else f"Saved to Meko memory as **{res['fix_id']}**, with the RCA report and the conversation turn."))
        if st.button("Show Meko's decision trace for this ticket"):
            trace = decision_trace(datapack_id, case["conv"], res["message_id"])
            if trace and trace.get("memory_hits") is not None:
                hits, used = trace["memory_hits"], prop["reused_fix_id"]
                st.write(f"Meko's search for this ticket returned {len(hits)} memory hit(s) and {len(trace.get('kb_hits', []))} KB hit(s). "
                         "Approved fixes start with \"Fix\"; the others are observations Meko extracted from earlier tickets.")
                for h in hits:
                    mark = "✅ **the fix the agent applied**: " if used and h["text"].startswith(f"Fix {used} ") else ""
                    st.markdown(f"- {mark}score {h['score']:.2f}: {md(h['text'][:160])}…")
            else:
                st.info(f"Trace not ready yet (Meko ingests it within a minute); try again. {trace}")

st.divider()
st.subheader("Recent decisions")
st.dataframe(store.query("""SELECT p.ticket_id, p.agent_id, p.route, p.reused_fix_id, d.decision, d.decided_by, d.decided_at
                            FROM proposals p JOIN decisions d USING (proposal_id) JOIN runs r ON r.run_id = p.run_id
                            WHERE r.datapack_id = ? AND r.arm = 'full' ORDER BY d.decided_at DESC LIMIT 20""", (datapack_id,)),
             hide_index=True, width="stretch")
