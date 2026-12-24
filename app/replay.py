"""Offline views of one frozen evaluation and two independent simulator exercises."""
import csv
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from statistics import mean

import streamlit as st

from app.components import comparison, evidence_panel
from eval.audit import effort, reconcile
from inventory import inspect_inventory
from pipeline_sim import PipelineSim

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "eval/results"
FULL = "full-20261221T142907"
LATEST, EARLIER = "December 24 run (latest)", "December 21 run"
ARMS = {"full": "Meko memory", "kb": "Runbooks", "none": "No Meko"}
STORY = {"T-002": "01   Learn", "T-024": "02   Reuse", "T-033": "03   Exception",
         "H-001": "04   Try A", "H-002": "05   Try B"}


@st.cache_data(show_spinner=False)
def trace_audit():
    trace = json.loads((RESULTS / f"report-{FULL}/traces.json").read_text(encoding="utf-8"))
    searched, approved = reconcile(snapshot()[0], trace)
    return trace["tickets"], searched, approved


def trace_panel(tid, full, triage):
    receipt = trace_audit()[0][tid]
    cited = full["reused_fix_id"]
    candidates = {k["fix_id"] for k in triage.get("known_fixes", []) if k["applies"]}
    matched = receipt["exact_matches"]
    details = []
    for hit in matched:
        fid = hit["fix_id"]
        status = "Returned"
        if fid == cited:
            status = "Approved reuse" if full["decision"] == "approved" else "Citation declined"
        elif fid in candidates:
            status = "Triage candidate · unused"
        details.append({"Rank": hit["rank"], "Source": hit["source"], "Fix": fid, "Score": round(hit["score"], 3),
                        "Review history": status})
    lead = next((d for d in details if d["Fix"] == cited), None)
    lead = lead or next((d for d in details if d["Fix"] in candidates), None)
    if lead:
        st.markdown(f"**Meko trace** · {lead['Fix']} ranked **{lead['Rank']} of {receipt['memory_hits']}**"
                    f" · {lead['Review history']}")
    with st.expander(f"Recorded searches and {len(matched)} exact fix matches"):
        st.write("  ·  ".join(f"{key.replace('_', ' ')} · **{value}**" for key, value in receipt["searches"].items()))
        st.caption("Rank includes all returned memories. Only exact matches to earlier reviewed fixes appear below. "
                   "The saved proposal and review determine reuse.")
        if details:
            comparison(details)
        else:
            st.write("No earlier reviewed fix matched the returned text.")


def efficiency(rows):
    st.markdown("**First occurrences → repeats with Meko memory**")
    first, repeat = (effort(rows, kind) for kind in ("first", "repeat"))
    for col, (key, label, fmt) in zip(st.columns(4), [
        ("seconds", "Time to proposal", "{:.1f} s"), ("tokens", "Tokens", "{:,.0f}"),
        ("tool_steps", "Tool steps", "{:.1f}"), ("cost_usd", "Model cost", "${:.5f}")]):
        col.metric(label, fmt.format(repeat[key]), f"{(repeat[key]/first[key]-1):+.0%} from {fmt.format(first[key])}",
                   delta_color="inverse")
    st.caption("Mean per ticket across 10 first occurrences and 28 repeats. Groups differ in composition. "
               "Estimated model cost excludes the judge.")
    _, searched, approved = trace_audit()
    st.info(f"All three searches succeeded on {searched} tickets. {len(approved)} approved reuses matched an earlier "
            f"fix verbatim. {sum(r['rank'] > 3 for r in approved)} of those fixes ranked below the top three memories.")


def decision_browser(path):
    records = json.loads(path.read_text(encoding="utf-8"))
    reused = [tid for tid, r in records.items() if r["status"] == "approved" and r["cited_fix_id"]]
    st.markdown(f"**Inspect the {len(records)} reviewed proposals · {len(reused)} approved reuses**")
    order = sorted(records, key=lambda tid: tid not in reused)
    tickets = read_tickets()
    tid = st.selectbox("Ticket", order, format_func=lambda t: f"{t} · {tickets[t]['subject']}")
    r = records[tid]
    st.caption(f"{r['agent_id']} · {r['route']} · {r['tool_steps']} steps · {r['llm_calls']} model calls · "
               f"{r['wall_ms']/1000:.1f} s · {r['status']}")
    if tid in reused:
        author = "simulated correction" if r["learned_by"] == "human" else r["learned_by"]
        st.success(f"{r['source_ticket_id']} · {author} → {tid} · {r['agent_id']} approved reuse of {r['fix_id']}")
    elif r["cited_fix_id"]:
        st.warning(f"Citation declined · {r['cited_fix_id']}. The simulated reviewer supplied {r['fix_id']}.")
    else:
        st.write(f"New reviewed fix · {r['fix_id']}")
    for fid, reason in r["withheld"].items():
        st.write(f"**Excluded {fid}** · {reason}")
    st.write(f"**Shown to the final agent** · {', '.join(r['shown_ids']) or 'No earlier fixes'}")
    with st.expander("Search timing and decision record"):
        st.json(r)


def read_tickets():
    tickets = {}
    for name in ("tickets", "holdouts"):
        lines = (ROOT / f"data/tickets/{name}.jsonl").read_text(encoding="utf-8").splitlines()
        for ticket in map(json.loads, filter(str.strip, lines)):
            tickets[ticket["ticket_id"]] = ticket
    return tickets


@st.cache_data(show_spinner=False)
def snapshot():
    with (RESULTS / f"report-{FULL}/results.csv").open(encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    proposals, fixes = {}, {}
    bundle = RESULTS / f"report-{FULL}/replay.json"
    if bundle.exists():
        saved = json.loads(bundle.read_text(encoding="utf-8"))
        if saved["run_id"] != FULL:
            raise ValueError("Replay package belongs to a different run")
        return rows, saved["proposals"], saved["fixes"]
    path = RESULTS / "store.db"
    if path.exists():
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            for row in db.execute("SELECT ticket_id,proposal,triage FROM proposals WHERE run_id=?", (FULL,)):
                proposals[row["ticket_id"]] = (json.loads(row["proposal"]), json.loads(row["triage"]))
            for row in db.execute("SELECT fix_id,source_ticket_id,learned_by,text FROM fixes WHERE run_id=?", (FULL,)):
                fixes[row["fix_id"]] = dict(row)
    return rows, proposals, fixes


def metrics(rows):
    output = []
    for arm, label in ARMS.items():
        group = [r for r in rows if r["arm"] == arm]
        correct = sum(int(r["fix_correct"]) for r in group)
        output.append({"Configuration": label, "Correct": f"{correct}/{len(group)}",
                       **{k: round(mean(float(r[col]) for r in group), digits)
                          for k, col, digits in [("Seconds", "seconds", 1), ("Steps", "tool_steps", 1),
                                                 ("Calls", "llm_calls", 1), ("Tokens", "tokens", 0)]}})
    return output


def benchmark():
    scorecard = RESULTS / "phase3/scorecard.json"
    if scorecard.exists():
        version = st.radio("Evaluation", [LATEST, EARLIER], horizontal=True,
                           label_visibility="collapsed", key="benchmark-version")
        if version == LATEST:
            data = json.loads(scorecard.read_text(encoding="utf-8"))
            st.subheader("December 24 run · 45 tickets in three configurations")
            if "full" not in data["runs"]:
                st.warning("Only completed configurations are shown. No shared-memory result is available for this run.")
            if data.get("scoped"):
                st.info("This test index contained earlier incidents. Only current-run fixes entered the prompt. "
                        "Earlier results could occupy search positions.")
            comparison(data["metrics"])
            st.caption("Model-graded synthetic proposals. Time ends at proposal. Tokens, steps, calls and model cost are means.")
            st.caption(f"Estimated cost including judging · ${data['estimated_total_usd']:.5f}")
            if "full" in data["runs"] and (scorecard.parent / "decisions.json").exists():
                decision_browser(scorecard.parent / "decisions.json")
            with st.expander("Run IDs and code fingerprints"):
                st.json({"runs": data["runs"], "configuration": data["configuration"]})
            return
    rows, _, _ = snapshot()
    st.subheader("How often did the desk get it right?")
    group = st.radio("Ticket group", ["Repeats", "No dedicated runbook", "First occurrences", "Look-alikes", "All"],
                     horizontal=True, key="ticket-group")
    kinds = {"Repeats": "repeat", "First occurrences": "first", "Look-alikes": "near-miss", "No dedicated runbook": "repeat"}
    selected = [r for r in rows if group == "All" or r["kind"] == kinds[group]]
    if group == "No dedicated runbook":
        selected = [r for r in selected if r["family"] in {"rate_limit", "timezone_cutoff", "extract_timeout", "stale_report"}]
        st.caption("Exploratory subset of repeats in four families. General guides were still available.")
    full = [r for r in selected if r["arm"] == "full"]
    left, right = st.columns([3, 2], gap="large")
    with left:
        for result, color in zip(metrics(selected), ("#0b8069", "#538099", "#8c99aa")):
            correct, count = map(int, result["Correct"].split("/"))
            pct = correct / count * 100
            st.html(f"""<section class="measure"><div><b>{result['Configuration']}</b>
              <b>{correct} / {count} &nbsp; · &nbsp; {pct:.0f}%</b></div>
              <span><i style="width:{pct:.2f}%;background:{color}"></i></span></section>""")
    with right:
        approved = [r for r in full if r["decision"] == "approved" and r["reused_fix_id"]]
        humans = sum(r["reused_from_agent"] == "human" for r in approved)
        transfers = sum(r["reused_from_agent"] not in ("human", r["agent_id"]) for r in approved)
        st.metric("Approved reuses", len(approved))
        st.write(f"**{transfers}** from a different agent · **{humans}** from simulated corrections · "
                 f"**{len(approved)-transfers-humans}** from the same agent")
        st.caption(f"{sum(int(r['wrong_reuse']) for r in full)} wrong reuses recorded, including rejected proposals.")
    st.markdown("**Average work per ticket**")
    comparison(metrics(selected))
    st.caption("Time ends at proposal. Tokens include cached input and output. The full configuration changes context and routing.")
    if group == "Repeats":
        st.info("On repeats the full desk used fewer tool steps but took longer than runbooks alone. "
                "The new inventory shortcut is absent from this historical comparison.")
        efficiency(rows)
    with st.expander("Inspect individual scores and run IDs"):
        comparison([{k: r[k] for k in ("ticket_id", "arm", "fix_correct", "decision", "reused_fix_id", "seconds",
                                       "match_quality", "tokens", "run_id")} for r in selected])


def select_ticket(tid):
    st.session_state.replay_ticket = tid


def probe_panel(tid):
    path = RESULTS / "inventory-probe.json"
    if not path.exists():
        return
    probe = json.loads(path.read_text(encoding="utf-8"))
    row = next((r for r in probe["results"] if r["ticket_id"] == tid), None)
    if not row:
        return
    st.markdown(f"**Recorded Meko search · {probe['recorded_at'][:10]}**")
    st.caption(f"Separate unpromoted run {probe['run_id']} · {row['search_ms']:,} ms · {row['returned']} memories · "
               f"{row['steps']} simulator checks on this report. Historical conditions reconstructed for comparison only.")
    if row["inventory_sources"]:
        comparison([{"Rank": m["rank"], "Fix": m["fix_id"], "From": m["source"], "Original condition": m["condition"],
                     "Current evidence": "Consistent" if m["consistent"] else "Contradicted"}
                    for m in row["inventory_sources"]])
    else:
        st.write("No verified inventory source returned.")


def replay():
    tickets = read_tickets()
    rows, proposals, fixes = snapshot()
    requested = st.query_params.get("ticket", "")
    st.session_state.setdefault("replay_ticket", requested if requested in tickets else "T-002")
    with st.container(horizontal=True, gap="small"):
        for tid, label in STORY.items():
            st.button(label, key="go-" + tid, width="stretch", on_click=select_ticket, args=(tid,),
                      type="primary" if st.session_state.replay_ticket == tid else "secondary")
    tid = st.selectbox("Browse all tickets", list(tickets), key="replay_ticket",
                       format_func=lambda key: f"{key}   ·   {tickets[key]['subject']}", label_visibility="collapsed")
    ticket = tickets[tid]
    cases = [r for r in rows if r["ticket_id"] == tid]
    finding = inspect_inventory(ticket["subject"], ticket["body"], ticket["created_at"], PipelineSim(ticket))
    if not cases:
        st.subheader("Test a new report")
        st.write(ticket["body"])
        st.caption("Unscored exercise. Reveal a recorded Meko search and check the evidence locally. No model proposal or approval.")
        guess = st.radio("Would the late-file condition pass?", ["Yes", "No"], index=None, horizontal=True, key="guess-" + tid)
        if guess and finding and finding["kind"] != "unknown":
            if (guess == "Yes") == (finding["kind"] == "late"):
                st.success("Correct. The folder and arrival time decide whether the previous fix applies.")
            else:
                st.info("Check the watched folder and cutoff together.")
            evidence_panel(finding, condition=True)
            probe_panel(tid)
        elif guess:
            st.warning("More evidence is required. No condition matched.")
        return

    full = next(r for r in cases if r["arm"] == "full")
    prop, triage = proposals.get(tid, ({}, {}))
    source = fixes.get(full["reused_fix_id"])
    learned = next((f for f in fixes.values() if f["source_ticket_id"] == tid), None)
    left, right = st.columns([5, 6], gap="large")
    with left:
        st.caption(f"{ticket['reporter']}  ·  {ticket['created_at'][:10]}")
        st.text(ticket["body"])
    with right:
        st.caption(f"{full['agent_id']}  /  {full['tool_steps']} tool steps  /  {float(full['seconds']):.1f} s to proposal")
        if source:
            origin = "simulated correction" if source["learned_by"] == "human" else source["learned_by"]
            label = "Approved reuse" if full["decision"] == "approved" else "Reuse declined"
            st.markdown(f"**{label} · {source['fix_id']}**")
            st.write(f"{source['source_ticket_id']} · {origin} → {tid} · {full['agent_id']}")
            with st.expander("Read the source fix"):
                st.text(source["text"])
                st.button("Open source ticket", on_click=select_ticket, args=(source["source_ticket_id"],))
        elif tid == "T-033":
            st.markdown("**FIX-002 ruled out** · The export was on time. The sensor watched a different folder.")
        if learned:
            origin = "simulated correction" if learned["learned_by"] == "human" else learned["learned_by"]
            st.markdown(f"**{learned['fix_id']} learned** · {origin}")
        st.caption(f"Search quality {full['match_quality']} · Model review {full['decision']}")
    trace_panel(tid, full, triage)
    if finding:
        st.caption("Current simulator check on the same incident")
        evidence_panel(finding)
    if prop:
        with st.expander("Recorded diagnosis, evidence and proposed actions", expanded=not finding):
            st.text(prop["root_cause"])
            for point in prop["evidence"]:
                st.text("• " + point)
            for i, action in enumerate(prop["actions"], 1):
                st.text(f"{i}. {action}")
            st.json(triage, expanded=False)
    st.markdown("**Same ticket across three configurations**")
    comparison(metrics(cases))
