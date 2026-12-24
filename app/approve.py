"""Approval page: run the agents on a ticket, review the proposal, approve or correct it.

    streamlit run app/approve.py

Nothing reaches Meko's memory until you decide. Running the agents costs about $0.005-0.01 per ticket.
"""
import json
import os
import sys
import uuid
from pathlib import Path

import anthropic
import httpx
import streamlit as st
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app.components import evidence_panel  # noqa: E402
from app.replay import STORY, read_tickets  # noqa: E402
from agents import FAMILIES, MODEL  # noqa: E402
from meko_client import Meko, MekoError  # noqa: E402
from orchestrator import Desk, now, ticket_text  # noqa: E402
from store import Store  # noqa: E402
from writeback import UnconfirmedWrite  # noqa: E402

load_dotenv(ROOT / ".env")
# Benchmark tickets and holdouts, then unseen tickets for a live demo (data/demo/, outside every benchmark).
LIVE = [json.loads(line) for line in (ROOT / "data/demo/live-tickets.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
TICKETS = list(read_tickets().values()) + LIVE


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


def transfers(store, datapack_id):
    """Return only completed live reuses whose source and destination share a datapack."""
    return store.query("""SELECT f.source_ticket_id AS source, f.learned_by AS author, f.fix_id,
                                 p.ticket_id AS destination, p.agent_id AS resolver, k.inventory_kind AS condition
                          FROM proposals p JOIN decisions d USING(proposal_id)
                          JOIN writebacks w USING(proposal_id) JOIN proposal_context c USING(proposal_id)
                          JOIN proposal_checks k USING(proposal_id)
                          JOIN fixes f ON f.run_id=c.source_run_id AND f.fix_id=p.reused_fix_id
                                      AND f.memory_id=c.source_memory_id
                          JOIN runs src ON src.run_id=f.run_id AND src.datapack_id=c.datapack_id
                          WHERE c.datapack_id=? AND p.run_id LIKE 'live-%' AND d.decision='approved'
                                AND w.stage='done' AND w.fix_id=p.reused_fix_id
                          ORDER BY d.decided_at DESC, d.rowid DESC""", (datapack_id,))


def review(store, names, *, guided=False):
    packs = sorted((r for r in store.query("""SELECT r.datapack_id, MAX(r.started_at) AS last_run, COUNT(f.fix_id) AS fixes,
                                              COALESCE(SUM(f.promoted), 0) AS promoted
                                              FROM runs r LEFT JOIN fixes f ON f.run_id = r.run_id
                                              WHERE r.arm = 'full' AND r.datapack_id IS NOT NULL GROUP BY r.datapack_id""")
                    if r["datapack_id"] in names), key=lambda r: (r["fixes"] - r["promoted"], r["last_run"]), reverse=True)
    datapacks = [r["datapack_id"] for r in packs]
    with st.sidebar:
        st.header("Desk")
        if not datapacks:
            st.error("No evaluation datapack yet: run eval/run.py first.")
            st.stop()
        # Never use changing fix counts as widget identity.
        datapack_id = st.selectbox("Datapack", datapacks, format_func=names.get, key="selected_datapack")
        st.caption("Live decisions have unique LIVE fix IDs. Only matching, reviewed memories qualify for reuse.")
        learned = store.query("SELECT f.fix_id, f.learned_by, f.times_reused, f.promoted FROM fixes f JOIN runs r ON r.run_id = f.run_id "
                              "WHERE r.datapack_id = ? ORDER BY f.fix_id", (datapack_id,))
        st.subheader(f"Known fixes ({len(learned)})")
        st.dataframe(learned, hide_index=True, width="stretch")
        pending = store.query("""SELECT w.proposal_id, w.fix_id, w.stage, p.run_id, p.ticket_id
                                 FROM writebacks w JOIN proposals p USING(proposal_id) JOIN proposal_context c USING(proposal_id)
                                 WHERE c.datapack_id=? AND p.run_id LIKE 'live-%' AND w.stage<>'done'""", (datapack_id,))
        for job in pending:
            st.warning(f"{job['ticket_id']} · {job['fix_id']} · pending {job['stage']}")
            st.caption(f"Proposal {job['proposal_id']}")
            if st.button("Resume saved decision", key="resume-" + job["proposal_id"]):
                try:
                    client = Meko(agent_id="triage", datapack_id=datapack_id)
                    Desk("full", job["run_id"], store, client).resume(job["proposal_id"])
                    st.rerun()
                except (ValueError, MekoError, httpx.HTTPError, UnconfirmedWrite) as error:
                    st.error(str(error))

    st.subheader("Review desk")
    st.caption("Running the agents uses API credit. A proposal stays local until you approve it or supply a correction.")
    st.caption("Suggested order  ·  T-002  →  T-024  →  T-033  →  H-001  →  H-002" if guided else
               "Unseen tickets for a live demo  ·  " + ", ".join(t["ticket_id"] for t in LIVE) + " (end of the list)")

    choices = TICKETS
    if guided:
        order = {tid: i for i, tid in enumerate(STORY)}
        choices = sorted(TICKETS, key=lambda t: order.get(t["ticket_id"], len(order)))
        history = transfers(store, datapack_id)
        if history:
            last = history[0]
            st.success(f"Latest approved reuse · **{last['source']}** by {last['author']} → "
                       f"**{last['destination']}** by {last['resolver']} · {last['fix_id']}")
            with st.expander(f"All approved reuses ({len(history)})"):
                st.dataframe(history, hide_index=True, width="stretch")
    choice = st.selectbox("Ticket", choices, format_func=lambda t: f"{t['ticket_id']} · {t['subject']} ({t['reporter']})")
    st.code(ticket_text(choice), language=None, wrap_lines=True)

    case = st.session_state.get("case")
    if case and (case["datapack_id"] != datapack_id or case["ticket"]["ticket_id"] != choice["ticket_id"]):
        del st.session_state.case, st.session_state.desk

    if st.button("Run the agents", type="primary"):
        attempt = uuid.uuid4().hex
        run_id = f"live-{attempt}"
        with store.db:
            store.insert("runs", {"run_id": run_id, "arm": "full", "datapack_id": datapack_id, "model": MODEL,
                                  "ticket_ids": choice["ticket_id"], "started_at": now()})
        st.session_state.pop("case", None)
        st.session_state.pop("desk", None)
        try:
            with st.spinner("Searching Meko and checking the pipeline…"):
                desk = Desk("full", run_id, store, Meko(agent_id="triage", datapack_id=datapack_id), fix_prefix=f"LIVE{attempt[:12]}")
                st.session_state.case, st.session_state.desk = desk.propose(choice), desk
        except (anthropic.APIError, RuntimeError, httpx.HTTPError, KeyError) as error:
            st.error(f"Proposal unavailable ({type(error).__name__}). Check API access and quota. No decision was submitted.")
            return

    case = st.session_state.get("case")
    if case and case["datapack_id"] == datapack_id and case["ticket"]["ticket_id"] == choice["ticket_id"]:
        pid = case["proposal_id"]
        results = store.query("""SELECT d.decision, w.fix_id, w.message_id, w.stage FROM decisions d
                                 JOIN writebacks w USING(proposal_id) WHERE d.proposal_id=?""", (pid,))
        res = results[0] if results else None
        prop, tri, usage = case["proposal"], case["triage"], case["usage"]
        m = st.columns(5)
        m[0].metric("Route", case["route"])
        m[1].metric("Tool steps", case["steps"])
        m[2].metric("LLM calls", usage.llm_calls)
        m[3].metric("Seconds", f"{case['wall_ms'] / 1000:.0f}")
        m[4].metric("Cost", f"${usage.cost_usd:.4f}")
        st.caption("Meko duration  ·  " + "  ·  ".join(f"{k} {v:,} ms" for k, v in case["timings"].items()))
        evidence_panel(case["finding"], condition=True)
        for fid, reason in case["withheld"].items():
            st.warning(f"Excluded {fid} · {reason}")

        left, right = st.columns(2)
        with left:
            st.subheader("What Meko returned")
            memory = case["search"].get("results", {}).get("memory", [])
            fixes = [x for x in memory if (x.get("metadata") or {}).get("fix_id")]
            st.write(f"Match quality **{case['search'].get('match_quality')}**, {len(fixes)} known fix(es), "
                     f"{len(case['search'].get('results', {}).get('knowledge_base', []))} runbook chunk(s), "
                     f"{len(case['search'].get('results', {}).get('conversation', {}).get('hits', []))} earlier ticket(s).")
            for x in fixes:
                fid = x["metadata"]["fix_id"]
                label = "shown to final agent" if fid in case["shown_ids"] else "excluded" if fid in case["withheld"] else "search hit only"
                if fid in case["search"].get("followup_ids", []):
                    label += " · evidence search"
                author = x["metadata"].get("source") if x["agent_id"] == "human" else x["agent_id"]
                st.markdown(f"- **{x['metadata']['fix_id']}** · {author or 'reviewer'} · {x['score']:.2f} · {label}")
            st.subheader("Triage")
            st.write(f"Family **{tri['family']}**, severity {tri['severity']}, route **{tri['route']}**")
            st.caption(tri["signature"])
        with right:
            st.subheader(f"Proposal by {case['handler']}")
            if case["review_block"]:
                st.error(case["review_block"])
            if case["invalid_citation"]:
                st.error(f"Unverified citation {case['cited_fix_id']}. Correct the proposal or run the agents again.")
            elif prop["reused_fix_id"]:
                src = case["reused"]
                st.info(f"**{prop['reused_fix_id']}** · {src['source_ticket_id']} · {src['learned_by']} → "
                        f"{choice['ticket_id']} · {case['handler']}")
                with st.expander("Original reviewed fix"):
                    st.text(src["text"])
            st.markdown(f"**Root cause.** {md(prop['root_cause'])}")
            st.markdown("**Actions**\n" + "\n".join(f"1. {md(a)}" for a in prop["actions"]))
            with st.expander("Evidence and lesson"):
                st.markdown("\n".join(f"- {md(e)}" for e in prop["evidence"]))
                st.markdown(f"**Lesson for next time.** {md(prop['lesson'])}")
            if prop["escalate_to"]:
                st.warning(f"Escalate to: {prop['escalate_to']}")
            st.caption(f"Confidence {prop['confidence']}. Reply to reporter: {prop['reply_to_reporter']}")

        st.divider()
        if not res:
            st.subheader("Your decision")
            blocked = case["invalid_citation"] or case["review_block"]
            options = ["rejected", "escalated"] if blocked else ["approved", "rejected", "escalated"]
            decision = st.radio("Decision", options, horizontal=True, key="decision-" + pid,
                                format_func={"approved": "Approve as proposed", "rejected": "Reject and give the right fix",
                                             "escalated": "Record the other team's fix"}.get)
            with st.form("review-" + pid):
                human_fix, family, signature, lesson = None, "other", None, None
                if decision != "approved":
                    family = st.selectbox("Correct incident family", FAMILIES, index=FAMILIES.index("other"))
                    signature = st.text_input("Symptom", value=choice["subject"])
                    human_fix = st.text_area("Your fix")
                    lesson = st.text_area("Lesson for the next agent", help="Leave empty to reuse your correction verbatim.")
                note = st.text_input("Note")
                if st.form_submit_button("Submit decision", type="primary"):
                    desk = st.session_state.desk
                    try:
                        if desk.datapack_id != datapack_id:
                            raise ValueError("Datapack changed. Run the agents again.")
                        desk.decide(case, decision, human_fix, "on-call engineer (approval page)", note,
                                    human_family=family, human_signature=signature, human_lesson=lesson)
                        st.rerun()
                    except ValueError as error:
                        st.error(str(error))
                    except (MekoError, httpx.HTTPError, UnconfirmedWrite):
                        st.rerun()
        elif res["stage"] != "done":
            st.warning("Your decision is recorded. Use Resume saved decision in the sidebar to finish syncing with Meko.")
        else:
            reused = res["decision"] == "approved" and prop["reused_fix_id"] and res["fix_id"] == prop["reused_fix_id"]
            st.success(f"{res['decision'].capitalize()}. " + (f"Reuse of {res['fix_id']} counted; no new memory written."
                       if reused else f"Saved to Meko memory as **{res['fix_id']}**, with the RCA report and the conversation turn."))
            if st.button("Show Meko's decision trace for this ticket"):
                trace = decision_trace(datapack_id, case["conv"], res["message_id"])
                if trace and trace.get("memory_hits") is not None:
                    hits, used = trace["memory_hits"], res["fix_id"] if reused else None
                    st.write(f"Meko's search for this ticket returned {len(hits)} memory hit(s) and {len(trace.get('kb_hits', []))} KB hit(s). "
                             "Approved fixes start with \"Fix\"; the others are observations Meko extracted from earlier tickets.")
                    for h in hits:
                        mark = "✅ **Approved reuse** · " if used and h["text"].startswith(f"Fix {used} ") else ""
                        st.markdown(f"- {mark}score {h['score']:.2f}: {md(h['text'][:160])}…")
                else:
                    st.info(f"Trace not ready yet (Meko ingests it within a minute); try again. {trace}")

    st.divider()
    st.subheader("Recent decisions")
    st.dataframe(store.query("""SELECT p.ticket_id, p.agent_id, p.route,
                                CASE WHEN d.decision='approved' THEN p.reused_fix_id END AS approved_reuse,
                                d.decision, d.decided_by, d.decided_at
                                FROM proposals p JOIN decisions d USING (proposal_id) JOIN runs r ON r.run_id = p.run_id
                                WHERE r.datapack_id = ? AND r.arm = 'full' ORDER BY d.decided_at DESC LIMIT 20""", (datapack_id,)),
                 hide_index=True, width="stretch")


if __name__ == "__main__":
    st.set_page_config(page_title="Never Solve It Twice: approvals", layout="wide")
    from app.components import header

    header()
    try:
        review(Store(), meko_datapacks())
    except (KeyError, MekoError, httpx.HTTPError):
        st.error("Connect Meko with MEKO_API_KEY or open the offline dashboard.")
