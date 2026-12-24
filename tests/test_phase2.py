"""Inventory handoffs and dashboard exercises. All API boundaries are stubbed."""
import json
import os
import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import agents  # noqa: E402
from app.replay import EARLIER, LATEST, read_tickets  # noqa: E402
from inventory import RULES, inspect_inventory  # noqa: E402
from orchestrator import Desk  # noqa: E402
from pipeline_sim import PipelineSim  # noqa: E402
from test_orchestrator import FakeMeko, fake_triage, new_store  # noqa: E402

TICKETS = read_tickets()


def proposal(cited="", action="Reload the affected partition and verify the report"):
    return {"family": "late_file", "root_cause": "skipped sensor", "actions": [action], "evidence": ["skipped"],
            "confidence": "high", "reused_fix_id": cited, "escalate_to": "", "lesson": action, "reply_to_reporter": "Proposed"}


def adapt_response(usage, **kwargs):
    # Exercise the real adaptation prompt and schema with a fake Messages response.
    assert "tools" not in kwargs and kwargs["schema"] == agents.PROPOSAL_SCHEMA
    request = json.loads(kwargs["messages"][0]["content"])
    assert "fix_key" not in str(request) and "near_miss" not in str(request)
    ids = re.findall(r"- ((?:FIX|LIVE[a-f0-9]+)-\d+) \(", request["reviewed_fix"])
    assert len(ids) == 1
    usage.llm_calls += 1
    return SimpleNamespace(content=[SimpleNamespace(type="text", text=json.dumps(proposal(ids[0])))])


class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.meko, self.store = FakeMeko(), new_store("full-demo")
        self.addCleanup(self.store.db.close)
        self.enterContext(patch("orchestrator._evaluation_fixes", side_effect=AssertionError("answer key")))
        self.enterContext(patch.object(agents, "triage", side_effect=fake_triage))
        self.resolve = self.enterContext(patch.object(agents, "resolve", return_value=proposal()))
        self.messages = self.enterContext(patch.object(agents, "_create", side_effect=adapt_response))

    def run_ticket(self, tid):
        run_id = "live-" + tid
        self.store.upsert("runs", {"run_id": run_id, "datapack_id": "dp-test", "arm": "full", "started_at": "now"})
        desk = Desk("full", run_id, self.store, self.meko)
        return desk, desk.propose(TICKETS[tid])

    def learn(self):
        desk, first = self.run_ticket("T-002")
        self.assertEqual(first["handler"], "specialist")
        self.assertFalse(self.meko.memories)
        desk.decide(first, "approved")

    def test_cross_shift_learn_exception_and_holdouts(self):
        self.learn()
        desk, repeat = self.run_ticket("T-024")
        self.assertEqual(repeat["handler"], "resolver_us")
        self.assertEqual(repeat["reused"]["learned_by"], "specialist")
        self.assertEqual(set(repeat["timings"]), {"conversation_create", "context_search"})
        desk.decide(repeat, "approved")
        desk, exception = self.run_ticket("T-033")
        self.assertEqual(exception["withheld"], {"FIX-002": RULES["late"]})
        self.assertNotIn("FIX-002", self.resolve.call_args.args[2])
        self.assertFalse(exception["shown_ids"])
        desk.decide(exception, "rejected", "Align paths with ERP before the reload", human_lesson="Confirm the watched folder")
        self.assertEqual(self.meko.memories[-1]["metadata"]["exception_to"], ["FIX-002"])
        self.assertIn("Confirm the watched folder", self.meko.memories[-1]["memory"])
        for tid, fid, agent in [("H-001", "FIX-002", "resolver_eu"), ("H-002", "FIX-033", "resolver_us")]:
            desk, case = self.run_ticket(tid)
            self.assertEqual(case["shown_ids"], [fid])
            self.assertEqual((case["handler"], case["steps"], case["usage"].llm_calls), (agent, 5, 1))
            self.assertEqual(case["proposal"]["reused_fix_id"], fid)
            desk.decide(case, "approved")
        self.assertEqual(self.messages.call_count, 3)
        self.assertEqual(len(self.meko.memories), 2)
        self.assertEqual(self.store.query("SELECT times_reused FROM fixes ORDER BY fix_id"),
                         [{"times_reused": 2}, {"times_reused": 1}])

    def test_cannot_override_evidence_or_cite_excluded_fix(self):
        self.learn()
        self.resolve.return_value = proposal("FIX-002")
        desk, case = self.run_ticket("T-033")
        self.assertTrue(case["invalid_citation"])
        with self.assertRaisesRegex(ValueError, "unverified"):
            desk.decide(case, "approved")
        case["finding"]["kind"] = "late"
        with self.assertRaisesRegex(ValueError, "does not match"):
            desk.decide(case, "rejected", "bad review")
        self.assertEqual(len(self.meko.memories), 1)

    def test_wrong_folder_timeout_action_requires_correction(self):
        self.resolve.return_value = proposal(action="Increase the sensor timeout to six hours")
        desk, case = self.run_ticket("T-033")
        with self.assertRaisesRegex(ValueError, "different object path"):
            desk.decide(case, "approved")
        self.assertFalse(self.meko.memories)

    def test_refused_adaptation_hands_off(self):
        self.learn()
        with patch.object(agents, "adapt", return_value=proposal()):
            _, case = self.run_ticket("H-001")
        self.assertEqual(case["handler"], "specialist")
        self.assertFalse(case["shown_ids"])
        self.assertFalse(case["reused"])

    def test_no_matching_memory_cannot_skip_investigation(self):
        self.learn()
        self.meko.memories.clear()
        _, case = self.run_ticket("H-001")
        self.assertEqual(case["handler"], "specialist")
        self.messages.assert_not_called()

    def test_missing_or_conflicting_observations(self):
        t = TICKETS["H-001"]
        for problem in ("absent", "duplicate", "timestamp", "sensor", "partition", "date"):
            with self.subTest(problem=problem):
                sim = PipelineSim(t)
                obj = sim.gcs["add"][0]
                if problem == "absent":
                    sim.gcs["add"] = []
                    sim.gcs["remove"] = [obj["name"]]
                if problem == "duplicate":
                    sim.gcs["add"].append({**obj, "name": obj["name"].replace("dt=", "")})
                if problem == "timestamp":
                    obj["updated"] = "2026-12-20T08:15:00Z"
                if problem in {"sensor", "partition"}:
                    tool = "get_dag_run" if problem == "sensor" else "get_partition_stats"
                    sim.overrides = [r for r in sim.overrides if r["tool"] != tool]
                body = t["body"] if problem != "date" else "Missing stock levels on 9 December"
                self.assertEqual(inspect_inventory(t["subject"], body, t["created_at"], sim)["kind"], "unknown")


class DashboardTests(unittest.TestCase):
    def test_live_dashboard_resumes_setup_and_reviews_a_ticket(self):
        from streamlit.testing.v1 import AppTest

        from app.approve import meko_datapacks
        from store import Store

        meko_datapacks.clear()
        self.addCleanup(meko_datapacks.clear)
        store = Store(":memory:")
        self.addCleanup(store.db.close)
        packs = [{"datapack_id": "historical", "datapack_name": "nsit-eval"}]
        writes = []
        memories = []

        class Demo(FakeMeko):
            def __init__(self, agent_id, datapack_id):
                super().__init__()
                self.defaults["datapack_id"] = datapack_id
                self.memories = memories

            def call(self, tool, **kwargs):
                if tool == "datapack_list":
                    return packs
                if tool == "datapack_create":
                    packs.append({"datapack_id": "demo", "datapack_name": kwargs["name"]})
                    return packs[-1]
                if tool == "memory_add":
                    writes.append((self.defaults["datapack_id"], kwargs))
                return super().call(tool, **kwargs)

        self.enterContext(patch.dict(os.environ, MEKO_API_KEY="test", ANTHROPIC_API_KEY="test"))
        self.enterContext(patch("store.Store", return_value=store))
        self.enterContext(patch("app.approve.Meko", Demo))
        self.enterContext(patch("meko_client.Meko", Demo))
        self.enterContext(patch("eval.run.upload_knowledge", side_effect=[RuntimeError("interrupted"), None]))
        self.enterContext(patch.object(agents, "triage", side_effect=fake_triage))
        self.enterContext(patch.object(agents, "resolve", return_value=proposal()))
        self.enterContext(patch.object(agents, "_create", side_effect=adapt_response))
        ui = AppTest.from_file(str(ROOT / "app/dashboard.py"), default_timeout=20).run()
        ui.segmented_control[0].set_value("Live desk").run()

        def click(label):
            next(b for b in ui.button if b.label == label).click().run()
            self.assertFalse(ui.exception)

        click("Create demo datapack and upload documents")
        self.assertTrue(ui.error)
        ui.run()
        self.assertNotIn("Run the agents", [b.label for b in ui.button])
        click("Resume setup")
        self.assertEqual(len(packs), 2)
        self.assertEqual(ui.sidebar.selectbox[0].value, "demo")
        ticket = next(s for s in ui.selectbox if s.label == "Ticket")
        ticket.set_value(TICKETS["T-002"]).run()
        click("Run the agents")
        self.assertFalse(writes)
        click("Submit decision")
        self.assertEqual(writes[0][0], "demo")
        self.assertEqual(json.loads(writes[0][1]["metadata"])["inventory_condition"], "late")
        next(s for s in ui.selectbox if s.label == "Ticket").set_value(TICKETS["T-024"]).run()
        click("Run the agents")
        click("Submit decision")
        next(s for s in ui.selectbox if s.label == "Ticket").set_value(TICKETS["T-033"]).run()
        self.assertEqual(len(writes), 1)
        self.assertTrue(any("T-002" in s.value and "T-024" in s.value for s in ui.success))

    def test_replay_and_holdouts_need_no_api(self):
        from streamlit.testing.v1 import AppTest

        self.enterContext(patch("meko_client.Meko", side_effect=AssertionError("unexpected connection")))
        self.enterContext(patch("store.Store", side_effect=AssertionError("writeable store opened")))
        ui = AppTest.from_file(str(ROOT / "app/dashboard.py"), default_timeout=20).run()
        self.assertFalse(ui.exception)
        for tid in ("T-024", "T-033", "H-001", "H-002"):
            ui.button(key="go-" + tid).click().run()
            self.assertFalse(ui.exception)
            self.assertEqual(ui.selectbox[0].value, tid)
            if tid.startswith("H"):
                ui.radio[0].set_value("Yes" if tid == "H-001" else "No").run()
                self.assertTrue(ui.success)
        ui.segmented_control[0].set_value("Benchmark").run()
        self.assertFalse(ui.exception)
        # Opens on the latest run, the README headline: 22 of 28 repeats correct with Meko memory.
        self.assertEqual(ui.radio(key="benchmark-version").value, LATEST)
        self.assertIn("22/28", ui.dataframe[0].value["Correct"].tolist())
        ui.radio(key="benchmark-version").set_value(EARLIER).run()
        self.assertFalse(ui.exception)
        self.assertEqual(ui.metric[0].value, "22")
        ui.radio(key="ticket-group").set_value("No dedicated runbook").run()
        self.assertEqual(ui.dataframe[0].value["Correct"].tolist(), ["9/10", "2/10", "2/10"])

    def test_live_demo_tickets_follow_the_benchmark(self):
        from app.approve import LIVE, TICKETS as listed
        ids = [t["ticket_id"] for t in listed]
        self.assertTrue(LIVE and all(t["ticket_id"].startswith("L-") for t in LIVE))
        self.assertEqual(ids[-len(LIVE):], [t["ticket_id"] for t in LIVE])
        self.assertEqual(len(ids), len(set(ids)))
        self.assertNotIn("L-001", TICKETS)  # the replay and the benchmark never see them

    def test_learning_requires_explicit_replay_and_keeps_datapacks_separate(self):
        from streamlit.testing.v1 import AppTest

        calls = []

        class Client:
            def __init__(self, agent_id, datapack_id):
                self.dp = datapack_id

            def call(self, tool, **kwargs):
                calls.append((self.dp, tool, kwargs))
                result = {
                    "selflearning_status": {"quality": {"pct": 0, "searches": 1}, "open_fixes": ["add_context"],
                                            "todos": [{"id": "add_context", "title": "Add context"}]},
                    "selflearning_query_log": {"total": 1, "rows": [{"id": "abc", "query": "Inventory", "band": "low"}]},
                    "selflearning_shortfalls": {"searches": [{"log_id": "abc", "query": "Inventory", "band": "low"}]},
                    "selflearning_verify": {"before": {"band": "low"}, "after": {"band": "high"}, "outcome": "improved",
                                             "test_prompt_id": "saved"},
                }[tool]
                return dict(result, datapack_id=self.dp)

        self.enterContext(patch("app.learning.Meko", Client))
        ui = AppTest.from_string("""
import streamlit as st
from app.learning import learning
dp = st.selectbox("Pack", ["a", "b"])
learning(dp, allow_verify=dp == "a")
""", default_timeout=20).run()

        def click(label):
            next(b for b in ui.button if b.label == label).click().run()
            self.assertFalse(ui.exception)

        self.assertFalse(calls)
        click("Load recent searches")
        ui.selectbox[1].set_value("add_context").run()
        click("Load shortfalls")
        self.assertEqual(calls[-1][2]["todo_id"], "add_context")
        self.assertEqual(len(calls), 3)
        click("Replay with Meko")
        self.assertEqual(calls[-1][2]["log_id"], "abc")
        self.assertEqual([x.value for x in ui.metric[-2:]], ["low", "high"])
        click("Replay with Meko")
        self.assertEqual(calls[-1][2]["test_prompt_id"], "saved")
        ui.selectbox[0].select_index(1).run()
        self.assertFalse(ui.metric)
        click("Load recent searches")
        self.assertEqual(calls[-1][0], "b")
        self.assertNotIn("Replay with Meko", [b.label for b in ui.button])


if __name__ == "__main__":
    unittest.main()
