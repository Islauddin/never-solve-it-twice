"""Offline reconciliation of a paired benchmark and its small Meko trace export."""
import argparse
import csv
import json
from collections import Counter
from pathlib import Path
from statistics import mean, median

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / "eval/results/report-full-20261221T142907"
SEARCHES = {"memory_search", "knowledgebase_search", "conversation_search"}


def read(folder):
    with (folder / "results.csv").open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    trace = json.loads((folder / "traces.json").read_text(encoding="utf-8"))
    return rows, trace


def reconcile(rows, trace):
    pairs = {}
    for row in rows:
        key = (row["arm"], row["ticket_id"])
        if key in pairs:
            raise ValueError(f"Duplicate result for {key}")
        pairs[key] = row
    if set(pairs) != {(arm, tid) for tid in trace["tickets"] for arm in ("none", "kb", "full")}:
        raise ValueError("Unpaired tickets or missing traces")
    previous, approvals, searches = set(), [], 0
    for tid, receipt in trace["tickets"].items():
        row = pairs["full", tid]
        if row["run_id"] != trace["run_id"]:
            raise ValueError("Trace belongs to another evaluation")
        if any(pairs[arm, tid]["kind"] != row["kind"] for arm in ("kb", "none")):
            raise ValueError("Ticket group differs across arms")
        searches += all(receipt["searches"].get(s) == "ok" for s in SEARCHES)
        for hit in receipt["exact_matches"]:
            if hit["source"] not in previous or not 1 <= hit["rank"] <= receipt["memory_hits"]:
                raise ValueError(f"Out-of-order source or rank on {tid}")
        if row["decision"] == "approved" and row["reused_fix_id"]:
            matched = [m for m in receipt["exact_matches"] if m["fix_id"] == row["reused_fix_id"]]
            if len(matched) != 1:
                raise ValueError(f"Cannot substantiate approved reuse on {tid}")
            hit = matched[0]
            prior = pairs["full", hit["source"]]
            author = prior["agent_id"] if prior["decision"] == "approved" else "human"
            if author != row["reused_from_agent"]:
                raise ValueError(f"Source author mismatch on {tid}")
            origin = "correction" if author == "human" else "same" if author == row["agent_id"] else "other"
            approvals.append({**hit, "ticket": tid, "origin": origin})
        previous.add(tid)
    return searches, approvals


def effort(rows, kind, arm="full"):
    group = [r for r in rows if r["arm"] == arm and r["kind"] == kind]
    if not group:
        raise ValueError("The requested comparison requires first occurrences and repeats")
    times = [float(r["seconds"]) for r in group]
    result = {k: mean(float(r[k]) for r in group) for k in ("seconds", "tokens", "tool_steps", "llm_calls", "cost_usd")}
    return dict(result, count=len(group), median=median(times), correct=sum(int(r["fix_correct"]) for r in group))


def report(rows, trace):
    searches, verified = reconcile(rows, trace)
    origin = Counter(r["origin"] for r in verified)
    late = sum(m["rank"] > 3 for m in verified)
    lines = ["# Decision trace audit", "", f"Full run `{trace['run_id']}` · {len(trace['tickets'])} synthetic incidents",
             "", f"Meko logged successful memory, knowledge and conversation searches for {searches} tickets. "
             f"All {len(verified)} approved reuses have a unique exact-text match to an earlier fix in the same run. "
             f"{origin['other']} came from another agent, {origin['correction']} from a simulated reviewer correction "
             f"and {origin['same']} from the same agent.",
             "", f"{late} approved fixes appeared below the first three memory hits. Rank is the original position among all "
             "returned memories, including automatically extracted observations. The trace shows retrieval. "
             "The stored citation and review establish approved reuse.",
             "", "## Effort to reach a proposal", "",
             "| Configuration | Group | Correct | Mean time | Median time | Tokens | Steps | Model calls | Model USD |",
             "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    for arm in ("full", "kb", "none"):
        for kind in ("first", "repeat"):
            m = effort(rows, kind, arm)
            lines.append(f"| {arm} | {kind} | {m['correct']}/{m['count']} | {m['seconds']:.1f} s | {m['median']:.1f} s | "
                         f"{m['tokens']:,.0f} | {m['tool_steps']:.1f} | {m['llm_calls']:.1f} | {m['cost_usd']:.5f} |")
    lines += ["", "Values are per ticket. Costs use recorded model rates and exclude the judge. "
              "Time excludes reviewer work and delivery. First and repeat groups differ in composition. "
              "Routing and context differ across configurations. Look-alikes are excluded from this table.",
              "", "## Approved reuses", "", "| Source | Fix | Ticket | Origin | Rank |", "|---|---|---|---|---:|"]
    for m in verified:
        lines.append(f"| {m['source']} | {m['fix_id']} | {m['ticket']} | {m['origin']} | {m['rank']} |")
    lines += ["", "The origin column uses `other` for another agent, `same` for the same agent and "
              "`correction` for a simulated reviewer. The original run did not capture the full final model prompt.",
              "", "[Trace projection](traces.json) · [Benchmark rows](results.csv)", ""]
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=FOLDER)
    folder = parser.parse_args().folder
    content = report(*read(folder))
    (folder / "audit.md").write_text(content, encoding="utf-8")
    print(content.split("## Approved reuses")[0])
