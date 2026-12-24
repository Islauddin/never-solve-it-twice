"""Build a portable judge copy using an allowlist. Exclude local databases and credentials."""
import json
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from eval.audit import FOLDER, read, reconcile  # noqa: E402
from store import Store  # noqa: E402


def replay_data(database, run_id):
    store = Store.readonly(database)
    try:
        proposals = {r["ticket_id"]: [json.loads(r["proposal"]), json.loads(r["triage"])]
                     for r in store.query("""SELECT ticket_id,proposal,triage FROM proposals p
                         JOIN decisions d USING(proposal_id) WHERE p.run_id=?""", (run_id,))}
        fixes = {r["fix_id"]: r for r in store.query(
            "SELECT fix_id,source_ticket_id,learned_by,text FROM fixes WHERE run_id=?", (run_id,))}
        return {"run_id": run_id, "proposals": proposals, "fixes": fixes}
    finally:
        store.db.close()


def build(target):
    rows, trace = read(FOLDER)
    reconcile(rows, trace)
    bundle = FOLDER / "replay.json"
    replay = json.loads(bundle.read_text(encoding="utf-8")) if bundle.exists() else replay_data(
        ROOT / "eval/results/store.db", trace["run_id"])
    if set(replay["proposals"]) != set(trace["tickets"]) or replay["run_id"] != trace["run_id"]:
        raise ValueError("Replay is incomplete")
    include = ["README.md", "requirements.txt", ".env.example", ".gitignore", ".streamlit/config.toml",
               "MEKO_MCP_TOOLS.md", "agents.py", "inventory.py", "meko_client.py", "orchestrator.py", "pipeline_sim.py",
               "store.py", "writeback.py", "app/*.py", "eval/*.py", "tests/test_*.py", "data/README.md",
               "data/fixtures/*.json", "data/knowledge/*.md", "data/tickets/*.json*", "data/demo/*.jsonl", "docs/architecture.md",
               "docs/phase-2-demo.md", "docs/phase-3.md", "demo/*.mp4", "demo/*.md", "eval/results/inventory-probe*.json"]
    files = {path for pattern in include for path in ROOT.glob(pattern) if path.is_file()}
    for folder in [FOLDER, ROOT / "eval/results/phase3", ROOT / "eval/results/report-full-20261221T121454"]:
        files.update(p for p in folder.glob("*") if p.suffix in {".png", ".md", ".csv", ".json"} and p != bundle)
    target.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(target, "w", compression=ZIP_DEFLATED, compresslevel=7) as z:
        for path in sorted(files):
            if path.is_symlink() or path.suffix in (".db", ".env") or not path.resolve().is_relative_to(ROOT):
                raise ValueError("Unexpected file in public package")
            z.write(path, path.relative_to(ROOT).as_posix())
        z.writestr(bundle.relative_to(ROOT).as_posix(), json.dumps(replay, ensure_ascii=False))
    with ZipFile(target) as z:
        if z.testzip() is not None:
            raise ValueError("ZIP integrity check failed")
        print(f"Checked {len(z.namelist())} files in {target.name}")


if __name__ == "__main__":
    build(ROOT / "work/Never-Solve-It-Twice.zip")
