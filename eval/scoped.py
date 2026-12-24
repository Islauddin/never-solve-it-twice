"""Benchmark-only adapter for a shared test index. Keep only this run's reviewed memories."""
import argparse
import hashlib
import math
import secrets
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from agents import MODEL  # noqa: E402
from eval.run import TICKETS, configuration, handle_with_retry  # noqa: E402
from meko_client import Meko  # noqa: E402
from orchestrator import Desk, now  # noqa: E402
from store import Store  # noqa: E402


class CurrentRun:
    """Filter retrieval after ranking. Old memories can occupy result slots but cannot enter a prompt."""
    def __init__(self, client, store, run_id):
        self.client, self.store, self.run_id = client, store, run_id
        self.defaults = client.defaults

    def _keep(self, hits):
        ids = {r["memory_id"] for r in self.store.query(
            "SELECT memory_id FROM fixes WHERE run_id=? AND promoted=0 AND memory_id IS NOT NULL", (self.run_id,))}
        return [h for h in hits if (h.get("id") or h.get("memory_id")) in ids]

    def call(self, tool, **kwargs):
        if tool == "artifact_put":
            kwargs["filename"] = f"{self.run_id}-{kwargs['filename']}"
        result = self.client.call(tool, **kwargs)
        if tool == "context_search":
            raw = result["results"]
            filtered = {**raw, "memory": self._keep(raw["memory"]), "conversation": {"hits": [], "thread": []}}
            return {**result, "results": filtered}
        # A conversation-scoped recovery must find a possibly unacknowledged memory.
        if tool == "memory_search" and not kwargs.get("run_id"):
            return {**result, "results": self._keep(result["results"])}
        return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--database", required=True, type=Path)
    cli.add_argument("--budget-usd", required=True, type=float, help="stop threshold across all three arms")
    cli.add_argument("--resume", action="store_true")
    args = cli.parse_args()
    if not args.database.is_file() or not math.isfinite(args.budget_usd) or args.budget_usd <= 0:
        cli.error("Provide an existing comparison database and a positive budget")
    s = Store(args.database)
    rows = s.query("SELECT r.*, c.config FROM runs r LEFT JOIN run_configs c USING(run_id)")
    by_arm = {r["arm"]: r for r in rows}
    needed = {"none", "kb", "full"} if args.resume else {"none", "kb"}
    if (set(by_arm) != needed or len(rows) != len(needed)
            or any(not by_arm[a]["finished_at"] for a in ("none", "kb"))
            or (args.resume and by_arm["full"]["finished_at"])):
        cli.error("Use a dedicated database with one completed baseline and one completed runbook arm")
    config = configuration()
    ids = ",".join(t["ticket_id"] for t in TICKETS)
    dp = by_arm["kb"]["datapack_id"]
    if (not dp or any(r["ticket_ids"] != ids or r["config"] != config for r in rows)
            or (args.resume and by_arm["full"]["datapack_id"] != dp)):
        cli.error("Code, dataset or datapack differs across comparison runs")
    for arm in ("none", "kb"):
        actual = s.query("SELECT ticket_id FROM ticket_results WHERE run_id=? AND arm=? ORDER BY rowid",
                         (by_arm[arm]["run_id"], arm))
        if [r["ticket_id"] for r in actual] != ids.split(","):
            cli.error("Comparison data is incomplete")
    spent = s.query("SELECT COALESCE(SUM(cost_usd+judge_cost_usd),0) AS total FROM ticket_results")[0]["total"]
    run = by_arm["full"]["run_id"] if args.resume else f"full-{datetime.now(timezone.utc):%Y%m%dT%H%M%S}-{secrets.token_hex(4)}"
    digest = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    client = CurrentRun(Meko(agent_id="triage", datapack_id=dp), s, run)
    if not args.resume:
        with s.db:
            s.db.execute("CREATE TABLE IF NOT EXISTS retrieval_scope (run_id TEXT PRIMARY KEY, adapter_sha256 TEXT)")
            s.db.execute("INSERT INTO retrieval_scope VALUES (?,?)", (run, digest))
            s.insert("runs", dict(run_id=run, arm="full", started_at=now(), model=MODEL, datapack_id=dp, ticket_ids=ids))
            s.insert("run_configs", {"run_id": run, "config": config})
    elif not s.query("SELECT 1 FROM retrieval_scope WHERE run_id=? AND adapter_sha256=?", (run, digest)):
        cli.error("This run used a different retrieval policy")
    desk = Desk("full", run, s, client, fix_prefix="E" + run[-8:])
    seen = Counter()
    print(f"== {run}, combined spend so far ${spent:.5f}", flush=True)
    for ticket in TICKETS:
        tid = ticket["ticket_id"]
        done = s.query("SELECT 1 FROM ticket_results WHERE run_id=? AND ticket_id=?", (run, tid))
        if not done and spent >= args.budget_usd:
            sys.exit(f"Combined threshold reached before {tid}")
        if not ticket["near_miss"]:
            seen[ticket["family"]] += 1
        row = handle_with_retry(desk, ticket, seen[ticket["family"]])
        if not done:
            spent += row["cost_usd"] + row["judge_cost_usd"]
        print(f"{tid} {row['route']} steps={row['tool_steps']} reuse={row['reused_fix_id']} "
              f"correct={row['fix_correct']} total=${spent:.5f}", flush=True)
    s.execute("UPDATE runs SET finished_at=? WHERE run_id=?", (now(), run))


if __name__ == "__main__":
    main()
