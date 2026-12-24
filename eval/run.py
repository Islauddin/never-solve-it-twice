"""Replay tickets through the arms and record the results.

    python eval/run.py --arms none,kb,full --tickets dev        # the 10-ticket dev subset
    python eval/run.py --arms kb,full --tickets all --datapack <id>

kb and full need a datapack with the knowledge base indexed. Without --datapack a fresh
nsit-eval-<date>-<hex> datapack is created and data/knowledge/ is uploaded into it.
"""
import argparse
import base64
import hashlib
import json
import math
import secrets
import sys
import time
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import anthropic
import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from agents import MODEL, PRICE  # noqa: E402
from meko_client import Meko  # noqa: E402
from orchestrator import Desk, now  # noqa: E402
from store import Store  # noqa: E402
from writeback import UnconfirmedWrite  # noqa: E402

TICKETS = [json.loads(line) for line in (ROOT / "data/tickets/tickets.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
HOLDOUTS = [json.loads(line) for line in (ROOT / "data/tickets/holdouts.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
DEMO = ["T-002", "T-024", "T-033", "H-001", "H-002"]
# First occurrences, same-shift and cross-shift repeats, a no-runbook family and a near-miss.
DEV = ["T-001", "T-002", "T-004", "T-007", "T-008", "T-013", "T-015", "T-016", "T-018", "T-021"]


def configuration():
    """Fingerprint the actual checkout, including changes that have not been committed."""
    files = [ROOT / name for name in ("agents.py", "orchestrator.py", "inventory.py", "pipeline_sim.py",
                                      "meko_client.py", "store.py", "writeback.py", "eval/run.py")]
    for folder in ("fixtures", "tickets", "knowledge"):
        files.extend(sorted((ROOT / "data" / folder).glob("*")))
    digests = {path.relative_to(ROOT).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
               for path in files if path.is_file() and path.suffix in (".py", ".json", ".jsonl", ".md")}
    return json.dumps({"model": MODEL, "price": PRICE, "sha256": digests}, sort_keys=True)


def create_datapack(meko, *, demo=False):
    name = f"nsit-{'demo' if demo else 'eval'}-{datetime.now(timezone.utc):%Y%m%d}-{secrets.token_hex(2)}"
    r = meko.call("datapack_create", name=name, conversation_id=uuid.uuid4().hex,
                  description="Never Solve It Twice: synthetic Bramblecote Foods support desk.")
    datapack_id = r.get("datapack_id") or r.get("id")
    if not datapack_id:
        raise RuntimeError("Missing datapack ID. Check the account before creating another one.")
    print(f"created datapack {name} ({datapack_id})", flush=True)
    return datapack_id


def upload_knowledge(meko, datapack_id):
    conv, pending = uuid.uuid4().hex, []
    for path in sorted((ROOT / "data/knowledge").glob("*.md")):
        data = path.read_bytes()
        r = meko.call("knowledgebase_upload_document", conversation_id=conv, datapack_id=datapack_id, filename=path.name,
                      size=len(data), content_hash=hashlib.sha256(data).hexdigest(),
                      content_head_base64=base64.b64encode(data[:3072]).decode())
        if not r.get("already_uploaded"):
            httpx.post(r["url"], data=r["fields"], files={"file": (path.name, data)}, timeout=60).raise_for_status()
            pending.append((path.name, r["key"]))
    deadline = time.time() + 900
    while pending and time.time() < deadline:
        time.sleep(15)
        still = []
        for name, key in pending:
            state = str(meko.call("knowledgebase_document_status", conversation_id=conv, datapack_id=datapack_id, document_key=key).get("state", "")).lower()
            if state in ("failed", "error"):
                raise RuntimeError(f"indexing {name} failed")
            if state not in ("indexed", "ready", "completed", "complete", "succeeded", "done"):
                still.append((name, key))
        print(f"  knowledge base: {len(pending) - len(still)} indexed, {len(still)} waiting", flush=True)
        pending = still
    if pending:
        raise RuntimeError(f"still indexing after 15 minutes: {[n for n, _ in pending]}")


def handle_with_retry(desk, t, occurrence, tries=3):
    """Desk.handle resumes recorded reviews and retries diagnosis only before a decision was saved."""
    for attempt in range(1, tries + 1):
        try:
            return desk.handle(t, occurrence)
        except UnconfirmedWrite as e:
            pending = desk.store.query("""SELECT w.proposal_id FROM writebacks w JOIN proposals p USING(proposal_id)
                                          WHERE p.run_id=? AND p.ticket_id=? AND w.stage<>'done'""",
                                       (desk.run_id, t["ticket_id"]))
            if pending:
                e.add_note(f"Proposal {pending[0]['proposal_id']}. After checking Meko, resume with --resume-run {desk.run_id}")
            raise
        except (anthropic.APIConnectionError, anthropic.InternalServerError, httpx.TransportError) as e:
            if attempt == tries:
                raise
            print(f"  {t['ticket_id']}: {type(e).__name__} ({e}); retrying in {60 * attempt} s", flush=True)
            time.sleep(60 * attempt)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arms", default="none,kb,full")
    ap.add_argument("--tickets", default="dev", help="dev, demo, all (original 45), or comma-separated ticket ids")
    ap.add_argument("--database", type=Path, help="isolated SQLite store for a benchmark")
    ap.add_argument("--datapack", help="existing eval datapack id (knowledge base already indexed)")
    ap.add_argument("--resume-run", help="resume a single interrupted evaluation arm using its saved tickets and datapack")
    ap.add_argument("--budget-usd", type=float, default=1.0, help="stop before the next ticket once agents + judge cost this much")
    args = ap.parse_args()
    spent = 0.0

    arms = args.arms.split(",")
    if not math.isfinite(args.budget_usd) or args.budget_usd <= 0:
        ap.error("Provide a positive finite budget")
    if set(arms) - {"none", "kb", "full"} or len(arms) != len(set(arms)):
        ap.error("Choose distinct arms from none,kb,full")
    ids = {"dev": DEV, "demo": DEMO, "all": [t["ticket_id"] for t in TICKETS]}.get(args.tickets, args.tickets.split(","))
    store, datapack_id = Store(args.database) if args.database else Store(), args.datapack
    config = configuration()
    if args.resume_run:
        runs = store.query("SELECT * FROM runs WHERE run_id=? AND finished_at IS NULL", (args.resume_run,))
        if not runs or args.resume_run.startswith("live-") or runs[0]["model"] != MODEL:
            ap.error("Choose an unfinished evaluation run for the configured model")
        saved = runs[0]
        arms, ids, datapack_id = [saved["arm"]], saved["ticket_ids"].split(","), saved["datapack_id"]
        if saved["arm"] != "none" and not datapack_id:
            ap.error("Saved run is missing its datapack")
        previous = store.query("SELECT config FROM run_configs WHERE run_id=?", (args.resume_run,))
        if previous and previous[0]["config"] != config:
            ap.error("The benchmark code, pricing or data has changed since the run started")
    tickets = [t for t in TICKETS + HOLDOUTS if t["ticket_id"] in ids]
    if not tickets or len(tickets) != len(ids):
        ap.error("Provide distinct, known ticket IDs")
    ids = [t["ticket_id"] for t in tickets]
    if {"kb", "full"} & set(arms) and not datapack_id:
        datapack_id = create_datapack(Meko(agent_id="eval_runner", datapack_id=None))
        upload_knowledge(Meko(agent_id="eval_runner", datapack_id=datapack_id), datapack_id)

    for arm in ("none", "kb", "full"):  # kb only reads, so it runs before full writes into the datapack
        if arm not in arms:
            continue
        if args.resume_run:
            run_id, started = args.resume_run, saved["started_at"]
        else:
            run_id, started = f"{arm}-{datetime.now(timezone.utc):%Y%m%dT%H%M%S}-{secrets.token_hex(4)}", now()
            with store.db:
                store.insert("runs", {"run_id": run_id, "arm": arm, "datapack_id": datapack_id if arm != "none" else None,
                                      "model": MODEL, "ticket_ids": ",".join(ids), "started_at": started})
                store.insert("run_configs", {"run_id": run_id, "config": config})
        desk = Desk(arm, run_id, store, Meko(agent_id="triage", datapack_id=datapack_id) if arm != "none" else None)
        seen = Counter()
        print(f"\n== {run_id}: {len(tickets)} tickets")
        for t in tickets:
            if spent >= args.budget_usd and not store.query("SELECT 1 FROM ticket_results WHERE run_id=? AND ticket_id=?",
                                                          (run_id, t["ticket_id"])):
                sys.exit(f"budget of ${args.budget_usd:.2f} reached (${spent:.3f} spent); stopping before {t['ticket_id']}")
            if not t["near_miss"]:
                seen[t["family"]] += 1
            row = handle_with_retry(desk, t, seen[t["family"]])
            spent += row["cost_usd"] + row["judge_cost_usd"]
            print(f"{t['ticket_id']} {t['family']:<18} occ={row['occurrence']} route={row['route']:<11} "
                  f"steps={row['tool_steps']:>2} llm={row['llm_calls']:>2} tok={row['input_tokens'] + row['cache_read_tokens'] + row['cache_write_tokens'] + row['output_tokens']:>7} "
                  f"{row['wall_ms'] / 1000:5.1f}s reuse={row['reused_fix_id'] or '-':<8} {row['decision']:<9} correct={row['fix_correct']} "
                  f"${row['cost_usd'] + row['judge_cost_usd']:.4f} (total ${spent:.3f})", flush=True)
        store.upsert("runs", {"run_id": run_id, "arm": arm, "started_at": started, "finished_at": now()})


if __name__ == "__main__":
    main()
