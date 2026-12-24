"""Export a small, public projection of the original Meko traces with GET requests only."""
import argparse
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "eval/results"
HISTORICAL = "full-20261221T142907"


def project(turn, fixes, ticket):
    """Compare the full returned text to earlier fixes in this run. Do not infer use from a hit."""
    steps = turn.get("processing_steps") or []
    hits = turn.get("memory_hits") or []
    matched = []
    for position, hit in enumerate(hits, 1):
        fix = fixes.get(hit.get("text"))
        if fix and fix["source_ticket_id"] != ticket:
            matched.append({"fix_id": fix["fix_id"], "source": fix["source_ticket_id"],
                            "rank": position, "score": hit.get("score")})
    return {"memory_hits": len(hits), "exact_matches": matched,
            "searches": {s["name"]: s["status"] for s in steps if s.get("name") in
                         ("memory_search", "knowledgebase_search", "conversation_search")}}


def export(db, client, run_id):
    run = db.execute("SELECT * FROM runs WHERE run_id=? AND arm='full' AND finished_at IS NOT NULL", (run_id,)).fetchone()
    if not run or not run["datapack_id"]:
        raise ValueError("A completed full run is required")
    records = db.execute("""SELECT p.ticket_id,p.conversation_id,f.fix_id,f.text,f.source_ticket_id
        FROM proposals p JOIN decisions d USING(proposal_id)
        LEFT JOIN fixes f ON f.run_id=p.run_id AND f.source_ticket_id=p.ticket_id
        WHERE p.run_id=? ORDER BY p.rowid""", (run_id,)).fetchall()
    if [r["ticket_id"] for r in records] != run["ticket_ids"].split(","):
        raise ValueError("Review order differs from run order")
    fixes, tickets = {}, {}
    for record in records:
        tid = record["ticket_id"]
        path = f"/datapacks/{run['datapack_id']}/conversations/{record['conversation_id']}"
        data = client.get(path).raise_for_status().json()["data"]
        conv = data["conversation"]
        if (data["datapack_id"] != run["datapack_id"] or conv["id"] != record["conversation_id"]
                or len(conv["thread"]) != 1 or not conv["thread"][0]["input"].startswith(tid + " ")):
            raise ValueError(f"Unconfirmed conversation for {tid}")
        tickets[tid] = project(conv["thread"][0], fixes, tid)
        if record["text"]:
            fixes[record["text"]] = record
        if len(tickets) % 10 == 0:
            print(f"Read {len(tickets)} of {len(records)} recorded conversations", flush=True)
    return {"run_id": run_id, "tickets": tickets}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--database", type=Path, default=RESULTS / "store.db")
    cli.add_argument("--run", default=HISTORICAL)
    args = cli.parse_args()
    load_dotenv(ROOT / ".env")
    headers = {"Authorization": "Bearer " + os.environ["MEKO_API_KEY"], "User-Agent": "never-solve-it-twice/0.1"}
    try:
        with closing(sqlite3.connect(args.database.resolve().as_uri() + "?mode=ro", uri=True)) as db, \
                httpx.Client(base_url="https://api.mekodata.ai/api/v1", headers=headers, timeout=30) as client:
            db.row_factory = sqlite3.Row
            result = export(db, client, args.run)
    except httpx.HTTPError as error:
        raise SystemExit(f"Meko trace read failed ({type(error).__name__}). No export written.") from None
    folder = args.database.parent / ("report-" + args.run)
    folder.mkdir(exist_ok=True)
    (folder / "traces.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"Exported {len(result['tickets'])} traces")


if __name__ == "__main__":
    main()
