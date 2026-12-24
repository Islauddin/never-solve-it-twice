"""Two live, inference-free context searches against the unpromoted historical run.

Older fixes had no review-time conditions. Reconstruct their evidence for this diagnostic only.
Do not import those conditions as live approvals or give the agents a reference solution.
"""
import json
import sqlite3
import sys
import time
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from eval.run import HOLDOUTS, TICKETS  # noqa: E402
from inventory import RULES, inspect_inventory  # noqa: E402
from meko_client import Meko  # noqa: E402
from orchestrator import CONVERSATION_HIT_DISTANCE, Desk  # noqa: E402
from pipeline_sim import PipelineSim  # noqa: E402
from store import SCHEMA, Store  # noqa: E402

RUN = "full-20261221T121454"
RESULTS = ROOT / "eval/results"


def observe(ticket):
    sim = PipelineSim(ticket)
    result = inspect_inventory(ticket["subject"], ticket["body"], ticket["created_at"], sim)
    return (result or {}).get("kind"), sim.steps


def probe(desk, ticket, originals):
    text = f"{ticket['subject']}\n{ticket['body']}"[:2000]
    start = time.perf_counter()
    response = desk.meko.call("context_search", conversation_id=uuid.uuid4().hex, agent_id="triage",
                              query=text, limit=25, conversation_hit_distance=CONVERSATION_HIT_DISTANCE)
    elapsed = round((time.perf_counter() - start) * 1000)
    current, steps = observe(ticket)
    hits = response["results"]["memory"]
    _, sources = desk._approved_hits(hits, ticket["ticket_id"])
    inventory = []
    for rank, hit in enumerate(hits, 1):
        fid = (hit.get("metadata") or {}).get("fix_id")
        source = sources.get(fid)
        if not source or source["run_id"] != desk.run_id:
            continue
        tid = source["source_ticket_id"]
        original, _ = observe(originals[tid])
        if original in RULES:
            inventory.append({"source": tid, "fix_id": fid, "rank": rank, "condition": original,
                              "consistent": original == current})
    return {"ticket_id": ticket["ticket_id"], "search_ms": elapsed, "band": response.get("match_quality"),
            "returned": len(hits), "steps": steps, "condition": current, "inventory_sources": inventory}


def main():
    store = Store(":memory:")
    with closing(sqlite3.connect((RESULTS / "store.db").as_uri() + "?mode=ro", uri=True)) as db:
        db.backup(store.db)
    store.db.executescript(SCHEMA)
    dp = store.query("SELECT datapack_id FROM runs WHERE run_id=? AND finished_at IS NOT NULL", (RUN,))[0]["datapack_id"]
    client = Meko(agent_id="triage", datapack_id=dp)
    desk = Desk("full", RUN, store, client)
    originals = {t["ticket_id"]: t for t in TICKETS}
    data = {"run_id": RUN, "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "method": "Live Meko retrieval with retrospective simulator checks. No model proposal or decision.",
            "results": [probe(desk, t, originals) for t in HOLDOUTS]}
    output = json.dumps(data, indent=2)
    (RESULTS / "inventory-probe.json").write_text(output + "\n", encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
