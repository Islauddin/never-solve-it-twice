"""Offline test of the orchestrator: stub agents and a fake Meko, so no API calls and no quota.

    python tests/test_orchestrator.py
"""
import json
import re
import sys
import threading
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import agents  # noqa: E402
from orchestrator import Desk  # noqa: E402
from store import Store  # noqa: E402

TICKETS = {t["ticket_id"]: t for t in map(json.loads, (ROOT / "data/tickets/tickets.jsonl").read_text(encoding="utf-8").splitlines())}


class FakeMeko:
    """Keeps memories in a list and answers context_search with all of them."""
    def __init__(self):
        self.memories, self.calls, self.defaults = [], [], {"datapack_id": "dp-test"}

    def call(self, tool, **args):
        self.calls.append(tool)
        if tool == "memory_add":
            mid = str(uuid.uuid4())
            self.memories.append({"id": mid, "memory": args["text"], "agent_id": args["agent_id"], "score": 0.6,
                                  "metadata": json.loads(args["metadata"])})
            return {"results": [{"id": mid, "event": "ADD"}]}
        return {"conversation_create": {"id": uuid.uuid4().hex},
                "memory_search": {"results": list(self.memories)},
                "context_search": {"results": {"memory": list(self.memories), "knowledge_base": [],
                                               "conversation": {"hits": [], "thread": []}}, "match_quality": "mid"},
                "conversation_add_message": {"message_id": uuid.uuid4().hex}}.get(tool, {})


def fake_triage(text, context, usage):
    usage.llm_calls += 1
    known = re.findall(r"- (FIX-\d+) \(", context)
    return {"family": "schema_drift", "signature": "Cannot add fields", "severity": "SEV2", "notes": "",
            "known_fixes": [{"fix_id": f, "applies": True, "why": "same error"} for f in known],
            "route": "reuse" if known else "runbook"}


def fake_resolve(agent, text, brief, sim, usage, specialist=False, max_steps=None):
    usage.llm_calls += 1
    sim.call("get_dag_run", {"dag_id": "erp_orders_daily", "ds": "2026-11-01"})
    known = re.findall(r'"fix_id": "(FIX-\d+)"', brief)
    return {"family": "schema_drift", "root_cause": "new column", "actions": ["add the column"], "evidence": ["log"], "confidence": "high",
            "reused_fix_id": known[0] if known else "", "escalate_to": "", "lesson": "add the column to table and schema file", "reply_to_reporter": "on it"}


def fake_judge(proposal, reference, usage):
    usage.llm_calls += 1
    return {"required_met": [], "root_cause_matches": True, "wrong_action_taken": False, "fix_correct": True, "note": "ok"}


def new_store(run_id, datapack_id="dp-test"):
    store = Store(":memory:")
    store.upsert("runs", {"run_id": run_id, "arm": run_id.split("-")[0], "datapack_id": datapack_id, "started_at": "now"})
    return store


def seed_fix(store, meko, n, family, author, score):
    """A prior approved decision in the same datapack, in the original evaluation format."""
    fid, tid = f"FIX-{n:03d}", f"prior-{n}"
    text = f"Fix {fid} ({family}): sig. Lesson: general. This case: details {n}"
    store.upsert("runs", {"run_id": "prior", "arm": "full", "datapack_id": meko.defaults["datapack_id"], "started_at": "then"})
    store.upsert("proposals", {"proposal_id": "prior:" + tid, "run_id": "prior", "ticket_id": tid, "agent_id": author,
                               "status": "approved", "created_at": "then"})
    store.upsert("decisions", {"proposal_id": "prior:" + tid, "decision": "approved", "decided_by": "reviewer", "decided_at": "then"})
    store.upsert("fixes", {"run_id": "prior", "fix_id": fid, "source_ticket_id": tid, "learned_by": author,
                           "family": family, "memory_id": f"m{n}", "text": text})
    meko.memories.append({"id": f"m{n}", "memory": text, "agent_id": author, "score": score,
                          "metadata": {"fix_id": fid, "family": family, "run_id": "prior", "ticket_id": tid, "approved_by": "reviewer"}})


def test_learn_reuse_and_near_miss():
    agents.triage, agents.resolve, agents.judge = fake_triage, fake_resolve, fake_judge
    meko, store = FakeMeko(), new_store("full-test")
    desk = Desk("full", "full-test", store, meko)

    first = desk.handle(TICKETS["T-001"], 1)       # resolver_eu learns FIX-001
    repeat = desk.handle(TICKETS["T-008"], 2)      # resolver_us reuses it: no new memory
    near = desk.handle(TICKETS["T-021"], 2)        # near-miss reuses FIX-001: wrong, human fix learned

    assert first["decision"] == "approved" and first["reused_fix_id"] is None
    assert repeat["reused_fix_id"] == "FIX-001" and repeat["cross_agent"] == 1 and repeat["reused_from_agent"] == "resolver_eu"
    assert repeat["fix_correct"] == 1 and repeat["wrong_reuse"] == 0
    assert near["wrong_reuse"] == 1 and near["fix_correct"] == 0 and near["decision"] == "rejected"
    fixes = {f["fix_id"]: f for f in store.query("SELECT * FROM fixes")}
    assert set(fixes) == {"FIX-001", "FIX-021"}, fixes
    assert fixes["FIX-001"]["times_reused"] == 1 and fixes["FIX-021"]["learned_by"] == "human"
    assert [m["metadata"]["fix_id"] for m in meko.memories] == ["FIX-001", "FIX-021"]
    assert "F01" not in json.dumps(meko.memories), "answer keys must never reach Meko"
    assert "Lesson: add the column" in meko.memories[0]["memory"]          # the agent's own lesson
    assert "can be a rename" in meko.memories[1]["memory"]                  # the human's lesson for the near-miss
    assert meko.calls.count("conversation_add_message") == 3 and meko.calls.count("artifact_put") == 3
    for tool in ("conversation_create", "context_search"):
        assert meko.calls.count(tool) == 3


def test_curated_fixes_survive_extracted_memories():
    """Meko's own extracted memories often outscore curated fixes; every curated fix must still reach the agents."""
    from orchestrator import format_context
    extracted = [{"memory": f"User encountered problem {i}", "agent_id": "triage", "score": 0.9, "metadata": {}} for i in range(8)]
    curated = [{"memory": "Fix FIX-001 (schema_drift): ...", "agent_id": "resolver_eu", "score": 0.4, "metadata": {"fix_id": "FIX-001"}}]
    text = format_context(extracted + curated)
    assert "FIX-001" in text and text.count("User encountered") == 3


def test_known_fix_lane_hands_over_to_specialist():
    """With known fixes in memory the resolver checks them first; if none applies, the specialist takes over."""
    calls = []

    def resolve(agent, text, brief, sim, usage, specialist=False, max_steps=None):
        calls.append((agent, specialist, max_steps, "<resolver_notes>" in brief))
        return {**fake_resolve(agent, text, brief, sim, usage), "reused_fix_id": "",
                "confidence": "high" if specialist else "medium"}

    agents.triage, agents.resolve, agents.judge = fake_triage, resolve, fake_judge
    meko, store = FakeMeko(), new_store("full-lane")
    seed_fix(store, meko, 1, "schema_drift", "resolver_eu", 0.5)
    row = Desk("full", "full-lane", store, meko).handle(TICKETS["T-008"], 2)
    assert calls == [("resolver_us", False, 8, False), ("specialist", True, None, True)], calls
    assert row["route"] == "resolver>specialist" and row["agent_id"] == "specialist"


def test_agents_get_only_relevant_fixes():
    """Fixes of another family don't open the known-fix lane; the agents see the matching fixes and the best-scoring one."""
    seen = []

    def triage(text, context, usage):
        seen.append(("triage", context))
        return {**fake_triage(text, context, usage), "known_fixes": [], "route": "investigate"}

    def resolve(agent, text, brief, sim, usage, specialist=False, max_steps=None):
        seen.append((agent, brief))
        return fake_resolve(agent, text, brief, sim, usage)

    agents.triage, agents.resolve, agents.judge = triage, resolve, fake_judge
    meko, store = FakeMeko(), new_store("full-filter")
    for i, (family, score) in enumerate([("late_file", 0.7), ("rate_limit", 0.6), ("type_cast", 0.5)], 1):
        seed_fix(store, meko, i, family, "specialist", score)
    row = Desk("full", "full-filter", store, meko).handle(TICKETS["T-001"], 1)   # triage: schema_drift
    assert [s[0] for s in seen] == ["triage", "specialist"] and row["route"] == "specialist"
    assert seen[0][1].count("- FIX-00") == 3 and "This case" not in seen[0][1]      # triage: every fix, short form
    assert "FIX-001" in seen[1][1] and "details 1" in seen[1][1]                    # the best-scoring fix, in full
    assert "FIX-002" not in seen[1][1] and "FIX-003" not in seen[1][1]


def test_live_review_propose_then_decide():
    """The approval page: a proposal waits as pending, nothing reaches Meko memory until a person decides."""
    agents.triage, agents.resolve, agents.judge = fake_triage, fake_resolve, fake_judge
    meko, store = FakeMeko(), new_store("live-test")
    desk = Desk("full", "live-test", store, meko, fix_prefix="LIVE1")
    case = desk.propose(TICKETS["T-002"])
    assert store.query("SELECT status FROM proposals")[0]["status"] == "pending"
    assert "memory_add" not in meko.calls and "conversation_add_message" not in meko.calls
    # Streamlit runs the decision click in another thread than the one that ran the agents.
    out = {}
    worker = threading.Thread(target=lambda: out.setdefault("fix_id", desk.decide(
        case, "rejected", human_fix="The export ran late; cleared the sensor.", note="wrong root cause")))
    worker.start()
    worker.join()
    fix_id = out.get("fix_id")
    assert fix_id == "LIVE1-002" and store.query("SELECT status FROM proposals")[0]["status"] == "rejected"
    assert meko.memories[0]["agent_id"] == "human" and "cleared the sensor" in meko.memories[0]["memory"]


def test_none_arm_makes_no_meko_calls():
    agents.triage, agents.resolve, agents.judge = fake_triage, fake_resolve, fake_judge
    row = Desk("none", "none-test", new_store("none-test", None)).handle(TICKETS["T-001"], 1)
    assert row["meko_calls"] == 0 and row["tool_steps"] == 1 and row["llm_calls"] == 2


if __name__ == "__main__":
    test_learn_reuse_and_near_miss()
    test_curated_fixes_survive_extracted_memories()
    test_known_fix_lane_hands_over_to_specialist()
    test_agents_get_only_relevant_fixes()
    test_live_review_propose_then_decide()
    test_none_arm_makes_no_meko_calls()
    print("orchestrator tests OK")
