"""Offline regression checks. No API keys, network or benchmark database required."""
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import agents  # noqa: E402
from agents import resolve as real_resolve  # noqa: E402
from eval.run import handle_with_retry, main as run_evaluation  # noqa: E402
from eval.validate_data import check_partition  # noqa: E402
from orchestrator import Desk  # noqa: E402
from pipeline_sim import PipelineSim  # noqa: E402
from test_orchestrator import FakeMeko, TICKETS, fake_judge, fake_resolve, fake_triage, new_store, seed_fix  # noqa: E402
from writeback import UnconfirmedWrite, reconcile  # noqa: E402


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.multiple(agents, triage=fake_triage, resolve=fake_resolve, judge=fake_judge))
        self.meko = FakeMeko()
        self.store = new_store("full-test")
        self.addCleanup(self.store.db.close)
        self.desk = Desk("full", "full-test", self.store, self.meko)

    def test_live_correction_uses_reviewer_only(self):
        with patch("orchestrator._evaluation_fixes", side_effect=AssertionError("answer key accessed")):
            case = self.desk.propose(TICKETS["T-007"])
            with self.assertRaises(ValueError):
                self.desk.decide(case, "rejected", "   ")
            self.desk.decide(case, "rejected", "Fixed the exporter", human_family="late_file",
                             human_signature="Missing snapshot", human_lesson="Inspect the export history")
        memory = self.meko.memories[0]
        self.assertEqual(memory["memory"], "Fix FIX-007 (late_file): Missing snapshot. "
                         "Lesson: Inspect the export history This case: Fixed the exporter")
        self.assertEqual(memory["metadata"]["source"], "human")
        self.assertIsNone(self.store.query("SELECT fix_key FROM fixes")[0]["fix_key"])
        self.assertEqual(self.store.query("SELECT status FROM proposals")[0]["status"], "rejected")

    def test_approval_discards_draft_and_cannot_be_overwritten(self):
        case = self.desk.propose(TICKETS["T-001"])
        self.desk.decide(case, "approved", "do not publish")
        with self.assertRaises(ValueError):
            self.desk.decide(case, "rejected", "changed decision")
        self.assertEqual(self.meko.memories[0]["agent_id"], "resolver_eu")
        self.assertNotIn("do not publish", str(self.meko.memories))
        self.assertIsNone(self.store.query("SELECT fix_text FROM decisions")[0]["fix_text"])

    def test_different_attempts_and_datapacks(self):
        case = self.desk.propose(TICKETS["T-001"])
        again = self.desk.propose(TICKETS["T-001"])
        self.assertNotEqual(case["proposal_id"], again["proposal_id"])
        other = FakeMeko()
        other.defaults["datapack_id"] = "other"
        self.store.upsert("runs", {"run_id": "full-other", "arm": "full", "datapack_id": "other", "started_at": "now"})
        with self.assertRaises(ValueError):
            Desk("full", "full-other", self.store, other).decide(case, "approved")
        self.meko.defaults["datapack_id"] = "other"
        with self.assertRaises(ValueError):
            self.desk.decide(case, "approved")
        self.assertFalse(self.store.query("SELECT * FROM decisions"))
        self.assertFalse(self.meko.memories or other.memories)

    def test_fabricated_and_absent_citations_are_blocked(self):
        self.desk.handle(TICKETS["T-001"], 1)
        self.meko.memories.clear()
        for fid in ("FIX-001", "FIX-999"):
            with patch.object(agents, "resolve", lambda *a, **k: dict(fake_resolve(*a, **k), reused_fix_id=fid)):
                case = self.desk.propose(TICKETS["T-008"])
                self.assertTrue(case["invalid_citation"])
                self.assertIsNone(case["reused"])
                with self.assertRaises(ValueError):
                    self.desk.decide(case, "approved")
        self.assertEqual(self.store.query("SELECT times_reused FROM fixes")[0]["times_reused"], 0)

    def test_altered_or_self_sourced_hit_is_excluded(self):
        self.desk.handle(TICKETS["T-001"], 1)
        self.assertFalse(self.desk.propose(TICKETS["T-001"])["shown_ids"])
        hit = self.meko.memories[0]
        for key, value in [("id", "other-memory"), ("memory", "tampered"), ("agent_id", "other-agent"),
                           ("metadata", {**hit["metadata"], "run_id": "other-run"})]:
            with patch.dict(hit, {key: value}):
                self.assertFalse(self.desk.propose(TICKETS["T-008"])["shown_ids"])
        self.store.execute("DELETE FROM decisions")
        self.assertFalse(self.desk.propose(TICKETS["T-008"])["shown_ids"])

    def test_top_hit_not_shown_to_resolver_gets_no_credit(self):
        seed_fix(self.store, self.meko, 1, "late_file", "specialist", 0.9)
        seed_fix(self.store, self.meko, 2, "schema_drift", "specialist", 0.6)
        with patch.object(agents, "triage", lambda *a: dict(fake_triage(*a), known_fixes=[])), \
             patch.object(agents, "resolve", lambda *a, **k: dict(fake_resolve(*a, **k), reused_fix_id="FIX-001")):
            row = self.desk.handle(TICKETS["T-008"], 2)
        audit = self.store.query("SELECT * FROM proposal_context")[0]
        self.assertEqual(json.loads(audit["returned_ids"]), ["FIX-001", "FIX-002"])
        self.assertEqual(json.loads(audit["shown_ids"]), ["FIX-002"])
        self.assertEqual(audit["cited_fix_id"], "FIX-001")
        self.assertEqual((row["wrong_reuse"], row["cross_agent"], row["fix_correct"]), (1, 0, 0))
        self.assertIsNone(row["reused_fix_id"])
        self.assertEqual(self.meko.memories[-1]["metadata"]["source"], "simulated_reviewer")

    def test_corrected_reuse_is_not_reported_as_approved(self):
        self.desk.handle(TICKETS["T-001"], 1)
        row = self.desk.handle(TICKETS["T-021"], 2)
        data = json.loads(self.store.query("SELECT payload FROM writebacks WHERE fix_id='FIX-021'")[0]["payload"])
        meta = json.loads(data["message"]["metadata"])
        self.assertEqual(meta["cited_fix_id"], "FIX-001")
        self.assertIsNone(meta["reused_fix_id"])
        self.assertEqual(row["cross_agent"], 0)
        self.assertNotIn("add the column", data["message"]["output"])

    def fail_after(self, tool):
        call = self.meko.call
        failed = False

        def timeout(tool_name, **kwargs):
            nonlocal failed
            response = call(tool_name, **kwargs)
            if tool_name == tool and not failed:
                failed = True
                raise httpx.ReadTimeout("simulated lost acknowledgement")
            return response

        return patch.object(self.meko, "call", timeout)

    def test_lost_memory_response_recovers_without_repeating_add(self):
        with self.fail_after("memory_add"):
            with self.assertRaises(httpx.ReadTimeout):
                self.desk.handle(TICKETS["T-001"], 1)
        # A new Desk has no previous in-memory state.
        row = Desk("full", "full-test", self.store, self.meko).handle(TICKETS["T-001"], 1)
        self.assertIsNone(row["reused_fix_id"])
        self.assertEqual(self.meko.calls.count("memory_add"), 1)
        self.assertEqual(self.meko.calls.count("context_search"), 1)
        self.assertEqual(self.store.query("SELECT memory_id FROM fixes")[0]["memory_id"], self.meko.memories[0]["id"])

    def test_uncertain_memory_fails_closed(self):
        case = self.desk.propose(TICKETS["T-001"])
        with self.fail_after("memory_add"), self.assertRaises(httpx.ReadTimeout):
            self.desk.decide(case, "approved")
        self.meko.memories.clear()
        with self.assertRaises(UnconfirmedWrite):
            self.desk.decide(case, "approved")
        self.assertEqual(self.meko.calls.count("memory_add"), 1)
        self.assertFalse(self.store.query("SELECT * FROM fixes"))

    def test_failed_artifact_resumes_once_in_eval(self):
        with self.fail_after("artifact_put"), patch("eval.run.time.sleep"):
            result = handle_with_retry(self.desk, TICKETS["T-001"], 1)
        self.assertIsNone(result["reused_fix_id"])
        self.assertEqual(self.meko.calls.count("memory_add"), 1)
        self.assertEqual(self.meko.calls.count("context_search"), 1)
        self.assertEqual(self.meko.calls.count("artifact_put"), 2)
        self.assertEqual(self.meko.calls.count("conversation_add_message"), 1)
        self.assertEqual(self.store.query("SELECT times_reused FROM fixes")[0]["times_reused"], 0)

    def test_resume_cli_with_reopened_database(self):
        self.store.execute("UPDATE runs SET model=?, ticket_ids='T-001,T-008'", (agents.MODEL,))
        with self.fail_after("artifact_put"), self.assertRaises(httpx.ReadTimeout):
            self.desk.handle(TICKETS["T-001"], 1)
        reopened = new_store("temp")
        self.addCleanup(reopened.db.close)
        reopened.db.deserialize(self.store.db.serialize())
        with patch("eval.run.Store", return_value=reopened), patch("eval.run.Meko", return_value=self.meko), \
             patch.object(sys, "argv", ["run.py", "--resume-run", "full-test"]):
            run_evaluation()
        self.assertEqual(self.meko.calls.count("context_search"), 2)
        self.assertEqual(len(self.meko.memories), 1)
        self.assertEqual(reopened.query("SELECT times_reused FROM fixes")[0]["times_reused"], 1)
        self.assertEqual(len(reopened.query("SELECT * FROM writebacks WHERE stage='done'")), 2)
        self.assertTrue(reopened.query("SELECT finished_at FROM runs")[0]["finished_at"])

    def test_resubmission_does_not_increment_twice(self):
        self.desk.handle(TICKETS["T-001"], 1)
        case = self.desk.propose(TICKETS["T-008"])
        with self.fail_after("artifact_put"), self.assertRaises(httpx.ReadTimeout):
            self.desk.decide(case, "approved")
        for _ in range(2):
            self.assertEqual(self.desk.decide(case, "approved"), "FIX-001")
        self.assertEqual(self.store.query("SELECT times_reused FROM fixes")[0]["times_reused"], 1)
        self.assertEqual(self.meko.calls.count("track_token_usage"), 2)
        job = self.store.query("SELECT * FROM writebacks WHERE proposal_id=?", (case["proposal_id"],))[0]
        self.assertEqual((job["stage"], job["message_id"]), ("done", self.desk.last_message_id))

    def test_message_retries_use_same_seed(self):
        case = self.desk.propose(TICKETS["T-001"])
        with self.fail_after("conversation_add_message") as send:
            with patch.object(self.meko, "call", wraps=send) as calls:
                with self.assertRaises(httpx.ReadTimeout):
                    self.desk.decide(case, "approved")
                self.desk.resume(case["proposal_id"])
        seeds = [c.kwargs["seed"] for c in calls.call_args_list if c.args[0] == "conversation_add_message"]
        self.assertEqual(seeds, [case["proposal_id"]] * 2)
        self.assertEqual(self.meko.calls.count("artifact_put"), 1)

    def test_uncertain_token_tracking_never_sends_twice(self):
        case = self.desk.propose(TICKETS["T-001"])
        with self.fail_after("track_token_usage"), self.assertRaises(httpx.ReadTimeout):
            self.desk.decide(case, "approved")
        with self.assertRaises(UnconfirmedWrite):
            self.desk.resume(case["proposal_id"])
        with self.assertRaises(ValueError):
            reconcile(self.store, case["proposal_id"], "memory-absent")
        reconcile(self.store, case["proposal_id"], "usage-recorded")
        self.assertEqual(self.desk.resume(case["proposal_id"]), "FIX-001")
        self.assertEqual(self.meko.calls.count("track_token_usage"), 1)

    def test_model_pauses_are_bounded(self):
        response = SimpleNamespace(content=[], stop_reason="pause_turn")
        with patch.object(agents, "_create", return_value=response) as create:
            with self.assertRaisesRegex(RuntimeError, "turn limit"):
                real_resolve("resolver_eu", "ticket", "brief", PipelineSim(TICKETS["T-001"]), agents.Usage(), max_steps=2)
        self.assertEqual(create.call_count, 4)


class PageTests(unittest.TestCase):
    def test_switch_datapack_and_reopen_same_ticket(self):
        from streamlit.testing.v1 import AppTest

        store = new_store("full-A", "A")
        self.addCleanup(store.db.close)
        store.upsert("runs", {"run_id": "full-B", "arm": "full", "datapack_id": "B", "started_at": "later"})
        writes = []

        class OfflineClient(FakeMeko):
            def __init__(self, agent_id, datapack_id):
                super().__init__()
                self.defaults["datapack_id"] = datapack_id

            def call(self, tool, **args):
                if tool == "datapack_list":
                    return [{"datapack_id": p, "datapack_name": p} for p in ["A", "B"]]
                if tool == "memory_add":
                    writes.append((self.defaults["datapack_id"], args["text"]))
                return super().call(tool, **args)

        self.enterContext(patch("store.Store", return_value=store))
        self.enterContext(patch("meko_client.Meko", OfflineClient))
        self.enterContext(patch("dotenv.load_dotenv", return_value=False))
        self.enterContext(patch.multiple(agents, triage=fake_triage, resolve=fake_resolve))
        ui = AppTest.from_file(str(ROOT / "app/approve.py"), default_timeout=15).run()

        def click(label):
            next(b for b in ui.button if b.label == label).click().run()
            self.assertFalse(ui.exception)

        first_pack = ui.sidebar.selectbox[0].value
        click("Run the agents")
        ui.sidebar.selectbox[0].select_index(1).run()
        second_pack = ui.sidebar.selectbox[0].value
        self.assertNotEqual(first_pack, second_pack)
        self.assertNotIn("Submit decision", [b.label for b in ui.button])
        self.assertFalse(writes)
        click("Run the agents")
        ui.radio[0].set_value("rejected").run()
        ui.text_area[0].set_value("Reviewer correction")
        ui.text_area[1].set_value("Reviewer lesson")
        click("Submit decision")
        self.assertEqual(writes[0][0], second_pack)
        self.assertIn("Reviewer lesson", writes[0][1])
        self.assertIn("Reviewer correction", writes[0][1])
        self.assertEqual(ui.sidebar.selectbox[0].value, second_pack)
        click("Run the agents")
        click("Submit decision")
        self.assertEqual(len(writes), 2)
        self.assertNotEqual(writes[0][1].split()[1], writes[1][1].split()[1])
        runs = store.query("SELECT run_id, datapack_id FROM runs WHERE run_id LIKE 'live-%'")
        self.assertEqual(len(runs), 3)
        self.assertEqual([r["datapack_id"] for r in runs], [first_pack, second_pack, second_pack])
        self.assertEqual(len(store.query("SELECT * FROM decisions")), 2)


class SimulatorTests(unittest.TestCase):
    def test_all_partition_overrides(self):
        for t in TICKETS.values():
            sim = PipelineSim(t)
            for o in sim.overrides:
                if o["tool"] == "get_partition_stats":
                    self.assertIsNone(check_partition(sim.call(o["tool"], o["args"])), t["ticket_id"])
        self.assertTrue(check_partition({"partition_exists": False, "row_count": 0, "distinct_keys": 48000}))

    def test_paused_mart_missing_both_days(self):
        sim = PipelineSim(TICKETS["T-038"])
        for ds in ("2026-12-08", "2026-12-09"):
            self.assertIsNone(sim.call("get_dag_run", {"dag_id": "finance_revenue_mart", "ds": ds})["state"])
            stats = sim.call("get_partition_stats", {"table": "reporting.daily_revenue", "ds": ds})
            self.assertFalse(stats["partition_exists"])
            self.assertEqual(stats["distinct_keys"], 0)


if __name__ == "__main__":
    unittest.main()
