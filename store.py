"""Runs, proposals, decisions, learned fixes and per-ticket metrics.

SQLite for now. The SQL is kept to what Postgres also accepts, so moving to Meko's Postgres (AMP)
only changes connect() and the parameter style.
"""
import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY, arm TEXT NOT NULL, datapack_id TEXT, model TEXT,
    ticket_ids TEXT, started_at TEXT NOT NULL, finished_at TEXT);
CREATE TABLE IF NOT EXISTS proposals (
    proposal_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, ticket_id TEXT NOT NULL, agent_id TEXT NOT NULL,
    triage TEXT, proposal TEXT, conversation_id TEXT, route TEXT, root_cause TEXT, actions TEXT, reused_fix_id TEXT, escalate_to TEXT, confidence TEXT,
    status TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS decisions (
    proposal_id TEXT PRIMARY KEY, decided_by TEXT NOT NULL, decision TEXT NOT NULL,
    fix_text TEXT, note TEXT, decided_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS fixes (
    run_id TEXT NOT NULL, fix_id TEXT NOT NULL, fix_key TEXT, family TEXT, source_ticket_id TEXT, learned_by TEXT,
    memory_id TEXT, text TEXT, times_reused INTEGER NOT NULL DEFAULT 0, promoted INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (run_id, fix_id));
CREATE TABLE IF NOT EXISTS ticket_results (
    run_id TEXT NOT NULL, ticket_id TEXT NOT NULL, arm TEXT NOT NULL, family TEXT, fix_key TEXT,
    occurrence INTEGER, first_time INTEGER, near_miss INTEGER, shift TEXT, agent_id TEXT, route TEXT,
    wall_ms INTEGER, input_tokens INTEGER, cache_read_tokens INTEGER, cache_write_tokens INTEGER,
    output_tokens INTEGER, llm_calls INTEGER, tool_steps INTEGER, meko_calls INTEGER,
    cost_usd REAL, judge_cost_usd REAL, llm_ms INTEGER, meko_ms INTEGER,
    reused_fix_id TEXT, reused_from_agent TEXT, cross_agent INTEGER, match_quality TEXT,
    top_memory_score REAL, fix_correct INTEGER, wrong_reuse INTEGER, escalated INTEGER,
    decision TEXT, judge_note TEXT,
    PRIMARY KEY (run_id, ticket_id));
"""
KEYS = {"runs": ["run_id"], "proposals": ["proposal_id"], "decisions": ["proposal_id"],
        "fixes": ["run_id", "fix_id"], "ticket_results": ["run_id", "ticket_id"]}


class Store:
    def __init__(self, path=Path(__file__).resolve().parent / "eval/results/store.db"):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        # Streamlit runs each rerun in a new thread while the session keeps this connection; its calls are sequential.
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def upsert(self, table, row):
        cols, keys = list(row), KEYS[table]
        updates = ", ".join(f"{c} = excluded.{c}" for c in cols if c not in keys) or f"{keys[0]} = excluded.{keys[0]}"
        self.db.execute(f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join(':' + c for c in cols)}) "
                        f"ON CONFLICT ({', '.join(keys)}) DO UPDATE SET {updates}", row)
        self.db.commit()

    def query(self, sql, params=()):
        return [dict(r) for r in self.db.execute(sql, params)]

    def execute(self, sql, params=()):
        self.db.execute(sql, params)
        self.db.commit()
