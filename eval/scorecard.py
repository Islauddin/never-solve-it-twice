"""Publish a scorecard for the completed arms in a dedicated evaluation store."""
import argparse
import csv
import json
import sys
from pathlib import Path
from statistics import mean, median, quantiles

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from store import Store  # noqa: E402

LABELS = {"none": "No Meko", "kb": "Runbooks", "full": "Meko memory"}
GROUPS = {"first": "First occurrence", "repeat": "Repeat", "near-miss": "Look-alike"}


def decisions(store, run_id):
    """Small local receipt for each reviewed proposal. All remote account identifiers stay private."""
    rows = store.query("""SELECT p.ticket_id, p.route, p.agent_id, p.status, w.fix_id, w.stage, c.cited_fix_id,
                                  c.returned_ids,c.shown_ids,k.withheld,k.inventory_kind,k.timings,
                                  f.source_ticket_id, f.learned_by, tr.tool_steps, tr.llm_calls, tr.wall_ms,
                                  tr.fix_correct, tr.wrong_reuse
                           FROM proposals p JOIN proposal_context c USING(proposal_id)
                           JOIN proposal_checks k USING(proposal_id) JOIN decisions d USING(proposal_id)
                           JOIN writebacks w USING(proposal_id)
                           JOIN ticket_results tr ON tr.ticket_id=p.ticket_id AND tr.run_id=p.run_id
                           LEFT JOIN fixes f ON f.run_id=c.source_run_id AND f.memory_id=c.source_memory_id
                                            AND f.fix_id=p.reused_fix_id
                           WHERE p.run_id=? AND p.status=d.decision ORDER BY p.rowid""", (run_id,))
    result = {}
    for row in rows:
        tid = row.pop("ticket_id")
        for key in ("returned_ids", "shown_ids", "withheld", "timings"):
            row[key] = json.loads(row[key])
        if row["stage"] != "done" or tid in result:
            raise ValueError(f"Unfinished or duplicate decision for {tid}")
        if row["status"] == "approved" and row["cited_fix_id"]:
            fid = row["cited_fix_id"]
            if (row["source_ticket_id"] not in result or fid != row["fix_id"]
                    or result[row["source_ticket_id"]]["fix_id"] != fid
                    or fid not in row["shown_ids"] or fid not in row["returned_ids"] or fid in row["withheld"]):
                raise ValueError(f"Unconfirmed approved citation for {tid}")
        result[tid] = row
    return result


def build(store):
    runs = store.query("""SELECT r.*, c.config FROM runs r LEFT JOIN run_configs c USING(run_id)
                          WHERE finished_at IS NOT NULL ORDER BY started_at""")
    if not runs or len({r["arm"] for r in runs}) != len(runs):
        raise ValueError("Use a dedicated benchmark store with one completed run per measured arm")
    if not runs[0]["config"] or len({(r["config"], r["ticket_ids"], r["model"]) for r in runs}) != 1:
        raise ValueError("Code, ordered tickets or model differ across runs")
    output = {"configuration": json.loads(runs[0]["config"]), "runs": {}, "metrics": []}
    if store.query("SELECT 1 FROM sqlite_master WHERE type='table' AND name='retrieval_scope'"):
        scope = store.query("SELECT adapter_sha256 FROM retrieval_scope WHERE run_id=?",
                            (next((r["run_id"] for r in runs if r["arm"] == "full"), None),))
        if scope:
            output["scoped"] = scope[0]["adapter_sha256"]
    all_rows = []
    for run in runs:
        arm = run["arm"]
        output["runs"][arm] = run["run_id"]
        rows = store.query("SELECT * FROM ticket_results WHERE run_id=? ORDER BY rowid", (run["run_id"],))
        if [r["ticket_id"] for r in rows] != run["ticket_ids"].split(",") or any(r["arm"] != arm for r in rows):
            raise ValueError("Stored results differ from the declared ticket sequence")
        for row in rows:
            row.pop("judge_note")
            row["kind"] = "near-miss" if row["near_miss"] else "first" if row["first_time"] else "repeat"
            row["tokens"] = sum(row[k] for k in ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens"))
            row["seconds"] = row["wall_ms"] / 1000
        for kind, title in GROUPS.items():
            part = [r for r in rows if r["kind"] == kind]
            if not part:
                continue
            times = [r["seconds"] for r in part]
            p95 = quantiles(times, n=100, method="inclusive")[94] if len(times) > 1 else times[0]
            output["metrics"].append({"Configuration": LABELS[arm], "Tickets": title,
                "Correct": f"{sum(r['fix_correct'] for r in part)}/{len(part)}",
                "Mean s": round(mean(times), 1), "Median s": round(median(times), 1), "P95 s": round(p95, 1),
                "Tokens": round(mean(r["tokens"] for r in part)), "Steps": round(mean(r["tool_steps"] for r in part), 1),
                "Calls": round(mean(r["llm_calls"] for r in part), 1),
                "Model USD": round(mean(r["cost_usd"] for r in part), 5)})
        all_rows.extend(rows)
    output["estimated_total_usd"] = round(sum(r["cost_usd"] + r["judge_cost_usd"] for r in all_rows), 5)
    return output, all_rows


def publish(store, folder):
    data, rows = build(store)
    folder.mkdir(parents=True, exist_ok=True)
    if "full" in data["runs"]:
        reviewed = decisions(store, data["runs"]["full"])
        if list(reviewed) != [r["ticket_id"] for r in rows if r["arm"] == "full"]:
            raise ValueError("Missing decision records")
        (folder / "decisions.json").write_text(json.dumps(reviewed, indent=2) + "\n", encoding="utf-8")
    with (folder / "measured.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    columns = list(data["metrics"][0])
    note = "This scorecard covers only the completed runs listed below. It does not borrow results from another evaluation."
    if "full" not in data["runs"]:
        note += " The shared-memory arm is absent. This comparison cannot establish a memory effect."
    if data.get("scoped"):
        note += (" The Meko arm used an existing test index with current-run fix filtering. "
                 "Earlier material could occupy search positions. Conversations and observations were withheld.")
    lines = ["# Phase 3 measurements", "", note, "", "| " + " | ".join(columns) + " |",
             "|" + "---|" * len(columns)]
    lines.extend("| " + " | ".join(str(r[c]) for c in columns) + " |" for r in data["metrics"])
    lines += ["", "Time ends at proposal. Steps, tokens, calls and estimated model charges are means per ticket. "
              "P95 uses linear interpolation. A model reviewed the synthetic proposals.",
              "", f"Total estimated cost including the judge was ${data['estimated_total_usd']:.5f}.", ""]
    lines.extend(f"- {LABELS[k]} · `{v}`" for k, v in data["runs"].items())
    lines += ["", "[Measured rows](measured.csv) · [Configuration and metrics](scorecard.json)", ""]
    (folder / "measurements.md").write_text("\n".join(lines), encoding="utf-8")
    (folder / "scorecard.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=ROOT / "eval/results/phase3")
    args = parser.parse_args()
    publish(Store.readonly(args.database), args.out)
