"""Regressions for real Meko response shapes, trace attribution and benchmark integrity."""
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import agents  # noqa: E402
from eval.audit import FOLDER, effort, read, reconcile  # noqa: E402
from eval.report import pick_runs  # noqa: E402
from eval.run import DEMO, HOLDOUTS, TICKETS, configuration  # noqa: E402
from eval.scorecard import build, decisions  # noqa: E402
from eval.scoped import CurrentRun  # noqa: E402
from eval.traces import project  # noqa: E402
from orchestrator import Desk  # noqa: E402
from test_orchestrator import FakeMeko, fake_judge, fake_triage, new_store, seed_fix  # noqa: E402
from test_phase2 import adapt_response, proposal  # noqa: E402


class SourceTests(unittest.TestCase):
    def setUp(self):
        self.client = FakeMeko()
        self.store = new_store("full-test")
        self.addCleanup(self.store.db.close)
        self.desk = Desk("full", "full-test", self.store, self.client)

    def test_legacy_metadata_requires_unique_identity_and_local_decision(self):
        seed_fix(self.store, self.client, 1, "schema_drift", "specialist", 0.7)
        hit = self.client.memories[0]
        meta = hit["metadata"]
        del meta["run_id"]
        meta["meko_datapack_id"] = "dp-test"

        def eligible():
            return self.desk._approved_hits([hit], "new")[0]

        self.assertEqual(eligible(), [hit])
        for bad in [{"desk_run_id": "other"}, {"proposal_id": "wrong"}, {"meko_datapack_id": "elsewhere"}]:
            with patch.dict(meta, bad):
                self.assertFalse(eligible())
        with patch.dict(hit, id="changed"):
            self.assertFalse(eligible())
        self.store.execute("DELETE FROM decisions")
        self.assertFalse(eligible())

    def test_shared_index_cannot_forward_past_answers(self):
        seed_fix(self.store, self.client, 1, "schema_drift", "specialist", 0.7)
        self.client.memories.append({"memory": "prior observation", "id": "other", "metadata": {}})
        scoped = CurrentRun(self.client, self.store, "full-test")
        raw = self.client.call("context_search")
        raw["results"]["conversation"]["hits"] = [{"content": "older solution"}]
        raw["results"]["knowledge_base"] = [{"chunk_text": "runbook"}]
        with patch.object(self.client, "call", return_value=raw):
            selected = scoped.call("context_search")["results"]
            self.assertEqual(selected["memory"], [])
            self.assertEqual(selected["conversation"]["hits"], [])
            self.assertEqual(selected["knowledge_base"], [{"chunk_text": "runbook"}])
        self.assertFalse(scoped.call("memory_search")["results"])
        self.assertEqual(len(scoped.call("memory_search", run_id="recover")["results"]), 2)
        same = CurrentRun(self.client, self.store, "prior")
        self.assertEqual(same.call("context_search")["results"]["memory"], [self.client.memories[0]])

    def test_receipts_require_confirmed_delivery_and_final_agent_visibility(self):
        self.enterContext(patch.object(agents, "triage", side_effect=fake_triage))
        self.enterContext(patch.object(agents, "resolve", return_value=proposal()))
        self.enterContext(patch.object(agents, "judge", side_effect=fake_judge))
        self.enterContext(patch.object(agents, "_create", side_effect=adapt_response))
        self.desk.handle(TICKETS[1], 1)
        self.desk.handle(TICKETS[23], 2)
        record = decisions(self.store, "full-test")["T-024"]
        self.assertEqual(record["source_ticket_id"], "T-002")
        self.assertNotIn("datapack_id", record)
        self.store.execute("UPDATE proposal_context SET shown_ids='[]' WHERE cited_fix_id IS NOT NULL")
        with self.assertRaisesRegex(ValueError, "Unconfirmed"):
            decisions(self.store, "full-test")

    def test_evidence_retry_recovers_only_reviewed_matching_inventory_source(self):
        self.enterContext(patch.object(agents, "triage", side_effect=fake_triage))
        self.enterContext(patch.object(agents, "resolve", return_value=proposal()))
        self.enterContext(patch.object(agents, "_create", side_effect=adapt_response))
        first = self.desk.propose(TICKETS[1])
        self.assertNotIn("memory_search", self.client.calls)
        self.desk.decide(first, "approved")
        original = self.client.call

        def miss(tool, **kwargs):
            result = original(tool, **kwargs)
            if tool == "context_search":
                result["results"]["memory"] = []
            if tool == "memory_search":
                self.assertIn("wait_for_inventory_file", kwargs["query"])
                self.assertNotIn("FIX-", kwargs["query"])
            return result

        with patch.object(self.client, "call", side_effect=miss):
            again = self.desk.propose(HOLDOUTS[0])
            self.assertEqual(again["search"]["followup_ids"], ["FIX-002"])
            self.assertEqual(again["shown_ids"], ["FIX-002"])
            self.assertEqual(again["usage"].llm_calls, 1)
            self.assertEqual(self.client.calls.count("memory_search"), 1)
            different = self.desk.propose(HOLDOUTS[1])
            self.assertFalse(different["shown_ids"])
            self.assertEqual(self.client.calls.count("memory_search"), 1)


class BenchmarkTests(unittest.TestCase):
    def test_no_trace_text_or_account_ids_in_export(self):
        turn = {"memory_hits": [{"text": "unrelated"}, {"text": "synthetic fix", "score": 0.7}],
                "input": "private", "user_id": "private", "processing_steps": []}
        source = {"fix_id": "FIX-010", "source_ticket_id": "T-010", "run_id": "private"}
        record = project(turn, {"synthetic fix": source}, "T-020")
        self.assertEqual(record["exact_matches"][0]["rank"], 2)
        self.assertNotIn("private", json.dumps(record))
        self.assertNotIn("synthetic fix", json.dumps(record))
        self.assertFalse(project(turn, {"synthetic fix": source}, "T-010")["exact_matches"])

    def test_historical_approvals_reconcile_and_a_missing_trace_fails(self):
        rows, trace = read(FOLDER)
        count, approvals = reconcile(rows, trace)
        self.assertEqual((count, len(approvals)), (45, 22))
        self.assertEqual(effort(rows, "repeat")["correct"], 23)
        self.assertEqual(effort(rows, "first")["count"], 10)
        trace["tickets"]["T-024"]["exact_matches"] = []
        with self.assertRaisesRegex(ValueError, "T-024"):
            reconcile(rows, trace)

    def test_comparison_requires_same_code_and_complete_pairs(self):
        s = new_store("full-test")
        self.addCleanup(s.db.close)
        for arm in ("full", "kb", "none"):
            run = arm + "-test"
            s.upsert("runs", dict(run_id=run, arm=arm, started_at="a", finished_at="b", ticket_ids="T-001", model="m"))
            s.upsert("ticket_results", dict(run_id=run, arm=arm, ticket_id="T-001"))
            with s.db:
                s.insert("run_configs", dict(run_id=run, config=configuration()))
        self.assertEqual(len(pick_runs(s, None)), 3)
        s.execute("UPDATE run_configs SET config='different' WHERE run_id='kb-test'")
        with self.assertRaisesRegex(SystemExit, "configurations"):
            pick_runs(s, None)
        s.execute("DELETE FROM run_configs")
        s.execute("DELETE FROM ticket_results WHERE arm='kb'")
        with self.assertRaisesRegex(SystemExit, "incomplete"):
            pick_runs(s, None)

    def test_practice_reports_excluded_from_full_benchmark(self):
        self.assertEqual(len(TICKETS), 45)
        self.assertEqual([t["ticket_id"] for t in TICKETS + HOLDOUTS if t["ticket_id"] in DEMO], DEMO)

    def test_partial_scorecard_excludes_unfinished_arms_and_judge_from_proposal_cost(self):
        store = new_store("none-test")
        self.addCleanup(store.db.close)
        store.upsert("runs", dict(run_id="kb-test", arm="kb", started_at="now"))
        store.execute("UPDATE runs SET ticket_ids='T-001', finished_at='done', model='m' WHERE arm='none'")
        with store.db:
            store.insert("run_configs", {"run_id": "none-test", "config": configuration()})
            store.insert("ticket_results", dict(run_id="none-test", ticket_id="T-001", arm="none",
                         first_time=1, near_miss=0, wall_ms=500, input_tokens=10, output_tokens=5, cache_read_tokens=2,
                         cache_write_tokens=3, tool_steps=4, llm_calls=2, fix_correct=1, cost_usd=.003, judge_cost_usd=.002,
                         judge_note="Private review"))
        card, rows = build(store)
        self.assertEqual(card["runs"], {"none": "none-test"})
        self.assertEqual(card["estimated_total_usd"], .005)
        self.assertEqual(card["metrics"][0]["Model USD"], .003)
        self.assertEqual(card["metrics"][0]["P95 s"], .5)
        self.assertEqual(card["metrics"][0]["Tokens"], 20)
        self.assertNotIn("judge_note", rows[0])


if __name__ == "__main__":
    unittest.main()
