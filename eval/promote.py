"""Promote fixes that were reused and approved again into the datapack's collective memory.

    python eval/promote.py --run full-20261221T104150            # list the candidates
    python eval/promote.py --run full-20261221T104150 --apply    # promote them (one-way)

Run it after a measured run, never during one: a promoted fix leaves Meko's memory bucket and comes back
only as a knowledge-base chunk that context_search's cut-off drops (docs/architecture.md, section 8).
"""
import argparse
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from meko_client import Meko  # noqa: E402
from store import Store  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True, help="a finished full-arm run id; its datapack's fixes are considered")
    ap.add_argument("--min-reuse", type=int, default=1, help="promote fixes reused and re-approved at least this often")
    ap.add_argument("--apply", action="store_true", help="promote them; without it, only list")
    args = ap.parse_args()

    store = Store()
    runs = store.query("SELECT datapack_id FROM runs WHERE run_id = ? AND arm = 'full'", (args.run,))
    if not runs or not runs[0]["datapack_id"]:
        sys.exit(f"no full-arm run {args.run} with a datapack")
    datapack_id = runs[0]["datapack_id"]
    fixes = store.query("""SELECT f.* FROM fixes f JOIN runs r ON r.run_id = f.run_id
                           WHERE r.datapack_id = ? AND f.times_reused >= ? AND f.promoted = 0 ORDER BY f.fix_id""",
                        (datapack_id, args.min_reuse))
    print(f"datapack {datapack_id}: {len(fixes)} fix(es) reused at least {args.min_reuse} time(s) and not yet promoted")
    for f in fixes:
        print(f"  {f['fix_id']:<16} learned by {f['learned_by']:<12} reused {f['times_reused']}x  {f['text'][:90]}")
    if not (args.apply and fixes):
        return
    r = Meko(agent_id="curator", datapack_id=datapack_id).call(
        "memory_promote", conversation_id=uuid.uuid4().hex, memory_ids=[f["memory_id"] for f in fixes])
    promoted = set(r.get("inserted_ids", [])) | set(r.get("updated_ids", []))
    for f in fixes:
        if f["memory_id"] in promoted:
            store.execute("UPDATE fixes SET promoted = 1 WHERE run_id = ? AND fix_id = ?", (f["run_id"], f["fix_id"]))
    print(f"promoted {len(promoted)}; not found: {r.get('not_found_ids', [])}")


if __name__ == "__main__":
    main()
