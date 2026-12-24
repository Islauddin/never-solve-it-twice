"""Check the synthetic dataset in data/. Run: python eval/validate_data.py"""
import json
import re
import sys
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pipeline_sim import PipelineSim  # noqa: E402

DATA = ROOT / "data"
PLACEHOLDER = re.compile(r"\{([a-z0-9_]+)\}")
VISIBLE = ["ticket_id", "created_at", "channel", "reporter", "subject", "body"]
HIDDEN = ["family", "fix_key", "near_miss", "params"]
REFS = {"dag_id": "dags", "upstream_dag": "dags", "table": "tables", "upstream_table": "tables",
        "conn_id": "connections", "source": "sources", "source_view": "sources", "base_table": "sources"}


def read_json(path):
    return json.loads((DATA / path).read_text(encoding="utf-8"))


def placeholders(obj):
    if isinstance(obj, str):
        return set(PLACEHOLDER.findall(obj))
    if isinstance(obj, dict):
        return set().union(set(), *(placeholders(v) for v in obj.values()), *(placeholders(k) for k in obj))
    if isinstance(obj, list):
        return set().union(set(), *(placeholders(v) for v in obj))
    return set()


def shift(created_at):
    return "eu" if int(created_at[11:13]) < 12 else "us"


def check_partition(stats):
    rows, keys = stats["row_count"], stats["distinct_keys"]
    if not 0 <= keys <= rows:
        return f"{keys} distinct keys for {rows} rows"
    if not stats["partition_exists"] and (rows or stats.get("last_modified")):
        return "absent partition has data or a modification time"


def check_missing_runs(sim, params):
    day = date.fromisoformat(params["last_good_ds"]) + timedelta(days=1)
    end = date.fromisoformat(params["ds"])
    while day <= end:
        ds = day.isoformat()
        run = sim.call("get_dag_run", {"dag_id": "finance_revenue_mart", "ds": ds})
        part = sim.call("get_partition_stats", {"table": "reporting.daily_revenue", "ds": ds})
        if "state" not in run or run["state"] is not None or part.get("partition_exists") is not False:
            yield f"paused mart has a run or partition for {ds}"
        day += timedelta(days=1)


def read_lines(path):
    return [json.loads(line) for line in (DATA / path).read_text(encoding="utf-8").splitlines() if line.strip()]


def ticket_errors(t, fixes, incidents, world):
    """Problems with one ticket's fix reference, parameters and simulated tool answers."""
    tid = t["ticket_id"]
    fix = fixes.get(t["fix_key"])
    if not fix:
        return [f"{tid}: unknown fix_key {t['fix_key']}"]
    errors = []
    if fix["family"] != t["family"] or fix["near_miss"] != t["near_miss"]:
        errors.append(f"{tid}: family or near_miss disagrees with {t['fix_key']}")
    if t["fix_key"] not in incidents:
        errors.append(f"{tid}: no incidents.json entry for {t['fix_key']}")

    params = t["params"]
    needed = placeholders(fix) | placeholders(incidents.get(t["fix_key"], {}))
    unresolved = needed - set(params) - {"ds_nodash"}
    if unresolved:
        errors.append(f"{tid}: unresolved placeholders {sorted(unresolved)}")
    unused = set(params) - needed - {"ds"}
    if unused:
        errors.append(f"{tid}: params never used {sorted(unused)}")
    for name, section in REFS.items():
        if name in params and params[name] not in world[section]:
            errors.append(f"{tid}: {name}={params[name]} is not in world.json {section}")
    if "task_id" in params and "dag_id" in params and params["task_id"] not in world["dags"].get(params["dag_id"], {}).get("tasks", []):
        errors.append(f"{tid}: task {params['task_id']} is not in {params['dag_id']}")
    if params.get("ds", "9") > t["created_at"][:10]:
        errors.append(f"{tid}: ds {params.get('ds')} is after the ticket date")

    if not unresolved and t["fix_key"] in incidents:
        sim = PipelineSim(t)
        for o in sim.overrides:
            answer = sim.call(o["tool"], o["args"])
            if isinstance(answer, dict) and answer.get("error"):
                errors.append(f"{tid}: override {o['tool']} {o['args']} answers {answer['error']}")
            elif placeholders(answer):
                errors.append(f"{tid}: {o['tool']} answer still has placeholders {sorted(placeholders(answer))}")
            elif o["tool"] == "get_partition_stats" and (problem := check_partition(answer)):
                errors.append(f"{tid}: {o['args']} {problem}")
        if "missing_ds" in params:
            errors.extend(f"{tid}: {problem}" for problem in check_missing_runs(sim, params))
    return errors


def main():
    errors = []
    tickets = read_lines("tickets/tickets.jsonl")
    fixes, incidents, world = read_json("tickets/fixes.json"), read_json("fixtures/incidents.json"), read_json("fixtures/world.json")
    kb_text = "\n".join(p.read_text(encoding="utf-8") for p in sorted((DATA / "knowledge").glob("*.md"))).lower()

    if len(tickets) < 30:
        errors.append(f"only {len(tickets)} tickets; the challenge needs at least 30")
    previous = ""
    seen = defaultdict(list)  # family -> [(ticket_id, near_miss, shift)]
    for n, t in enumerate(tickets, 1):
        tid = t.get("ticket_id", f"line {n}")
        missing = [f for f in VISIBLE + HIDDEN if f not in t]
        if missing:
            errors.append(f"{tid}: missing fields {missing}")
            continue
        if tid != f"T-{n:03d}":
            errors.append(f"{tid}: expected T-{n:03d}")
        if t["created_at"] <= previous:
            errors.append(f"{tid}: created_at is not after the previous ticket")
        previous = t["created_at"]
        errors.extend(ticket_errors(t, fixes, incidents, world))
        if t["fix_key"] in fixes:
            seen[t["family"]].append((tid, t["near_miss"], shift(t["created_at"])))

    # Tickets outside the benchmark: unseen reports for the replay and the live demo.
    extra = {"H": read_lines("tickets/holdouts.jsonl"), "L": read_lines("demo/live-tickets.jsonl")}
    for prefix, rows in extra.items():
        for n, t in enumerate(rows, 1):
            tid = t.get("ticket_id", f"{prefix} line {n}")
            missing = [f for f in VISIBLE + HIDDEN if f not in t]
            if missing:
                errors.append(f"{tid}: missing fields {missing}")
                continue
            if tid != f"{prefix}-{n:03d}":
                errors.append(f"{tid}: expected {prefix}-{n:03d}")
            if t["created_at"] <= tickets[-1]["created_at"]:
                errors.append(f"{tid}: must come after the last benchmark ticket")
            errors.extend(ticket_errors(t, fixes, incidents, world))

    for family, rows in seen.items():
        if rows[0][1]:
            errors.append(f"{family}: the first ticket is a near-miss")
        main = [r for r in rows if not r[1]]
        if len(main) < 3:
            errors.append(f"{family}: fewer than 3 tickets with the main fix")
        if all(r[2] == main[0][2] for r in main[1:]):
            errors.append(f"{family}: no repeat on the other shift from its first ticket")

    for key, fix in fixes.items():
        if fix["runbook"] and not (DATA / "knowledge" / fix["runbook"]).exists():
            errors.append(f"{key}: runbook {fix['runbook']} not found")
        for term in fix.get("kb_leak_terms", []):
            if term.lower() in kb_text:
                errors.append(f"{key}: the knowledge base gives away '{term}'")
    no_runbook = sorted(f["family"] for f in fixes.values() if not f["near_miss"] and not f["runbook"])
    if len(no_runbook) != 4:
        errors.append(f"expected 4 families without a runbook, found {no_runbook}")

    print(f"{len(tickets)} tickets, {len(fixes)} fixes, {len(seen)} families, "
          f"{sum(t['near_miss'] for t in tickets)} near-misses, {len(list((DATA / 'knowledge').glob('*.md')))} KB docs")
    for family, rows in seen.items():
        main = [r for r in rows if not r[1]]
        runbook = "runbook" if family not in no_runbook else "no runbook"
        print(f"  {family:18} {len(main)} main + {len(rows) - len(main)} near-miss | first {main[0][0]} ({main[0][2]}) | {runbook}")
    print(f"Outside the benchmark: {len(extra['H'])} holdouts, {len(extra['L'])} live demo tickets")
    for e in errors:
        print("ERROR", e)
    print("OK" if not errors else f"{len(errors)} error(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
