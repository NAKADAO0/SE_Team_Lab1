import tempfile
import time
import unittest
from pathlib import Path

from lab1 import AgentDriver, Conflict, Engine


class RoundtableTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.engine = Engine(Path(folder) / "runs.db", AgentDriver())
        self.addCleanup(self.engine.close)

    def wait(self, run, status):
        for _ in range(300):
            state = self.engine.get(run)
            if state["status"] != "running":
                self.assertEqual(state["status"], status, state.get("error"))
                return state
            time.sleep(.01)
        self.fail("roundtable timed out")

    def test_goal_peer_response_and_human_alternative_survive_handoff(self):
        source = (Path(__file__).resolve().parents[1] / "web/meeting-room.md").read_text(encoding="utf-8")
        run = self.engine.start("学生预约会议室", source, "demo")
        self.assertEqual(run["status"], "goal")
        self.assertFalse(any(m["actor"] not in {"system", "human"} for m in run["messages"]))
        self.engine.approve(run["id"], "goal", run["gate_token"])
        gate = self.wait(run["id"], "disagreement")
        self.assertEqual({m["round"] for m in gate["messages"] if m["actor"] == "product"}, {1, 2})
        self.assertTrue(any(m.get("responds_to") for m in gate["messages"] if m.get("round") == 2))
        self.assertGreaterEqual(len(gate["pending_issues"][0]["options"]), 2)
        with self.assertRaises(Conflict):
            self.engine.resume(run["id"])
        with self.assertRaises(Conflict):
            self.engine.approve(run["id"], "baseline", gate["gate_token"])
        choice = "选择一个楼栋试运行，验收后向全校开放"
        self.engine.decide(run["id"], gate["gate_token"], choice, "控制验证范围", "当前只有一个楼栋参与试点")
        base = self.wait(run["id"], "baseline")
        with self.assertRaises(Conflict):
            self.engine.decide(run["id"], gate["gate_token"], choice, "重复")
        self.engine.approve(run["id"], "baseline", base["gate_token"])
        design = self.wait(run["id"], "design")
        self.engine.approve(run["id"], "design", design["gate_token"])
        handoff = self.engine.export(run["id"])
        self.assertIn(choice, str(handoff["draft"]["design_items"]))
        self.assertEqual(handoff["handoff"]["decisions"][0]["background"], "当前只有一个楼栋参与试点")

    def test_relay_calls_each_participant_once_with_previous_statement(self):
        from roundtable import PANEL
        observed = []
        original = self.engine.driver.invoke
        def record(role, ctx):
            if ctx.get("stage") == "relay":
                observed.append((role, [m["actor"] for m in ctx["discussion"]]))
            return original(role, ctx)
        self.engine.driver.invoke = record
        first = self.engine.start("小班试用", "", "demo", "relay")
        amended = self.engine.interrupt(first["id"], "先为晚自习班试运行", "goal")
        with self.assertRaises(Conflict):
            self.engine.approve(first["id"], "goal", first["gate_token"])
        self.engine.approve(first["id"], "goal", amended["gate_token"])
        state = self.wait(first["id"], "baseline")
        self.assertEqual(state["goal"]["text"], "先为晚自习班试运行")
        self.assertEqual(observed, list(zip(PANEL, ([p] for p in ("coordinator", *PANEL[:-1])))))
        self.assertFalse(state["usage"])

    def test_multiple_major_disagreements_require_separate_current_decisions(self):
        from copy import deepcopy
        original = self.engine.driver.invoke
        def second_issue(role, ctx):
            result = original(role, ctx)
            if ctx.get("stage") == "synthesis":
                issue = deepcopy(result["proposal"]["issues"][0])
                issue["question"] = "试点是否向全校开放？"
                result["proposal"]["issues"].append(issue)
            return result
        self.engine.driver.invoke = second_issue
        goal = self.engine.start("试点", "", "demo")
        goal = self.engine.interrupt(goal["id"], "邀请一个楼栋先试用", "alternative")
        self.engine.approve(goal["id"], "goal", goal["gate_token"])
        gate = self.wait(goal["id"], "disagreement")
        self.assertIn("邀请一个楼栋先试用", [o["title"] for o in gate["pending_issues"][0]["options"]])
        updated = self.engine.interrupt(goal["id"], "用户暂为新生", "background")
        with self.assertRaises(Conflict):
            self.engine.decide(goal["id"], gate["gate_token"], "先试运行", "考虑成本")
        pending = self.engine.decide(goal["id"], updated["gate_token"], "先试运行", "考虑成本")
        self.assertEqual(pending["status"], "disagreement")
        with self.assertRaises(Conflict):
            self.engine.revise(goal["id"], "{}")
        self.engine.decide(goal["id"], pending["gate_token"], "仅新生", "核对反馈")
        self.assertEqual(len(self.wait(goal["id"], "baseline")["decisions"]), 2)

    def test_stream_usage_is_recorded_without_inventing_missing_cache_counts(self):
        import io
        import json
        from unittest.mock import patch
        driver = AgentDriver()
        driver.base, driver.model, driver.key = "https://example.invalid", "mock", "test"
        counters = {"prompt_tokens": 51, "completion_tokens": 12, "total_tokens": 63, "prompt_cache_hit_tokens": 20}
        packets = [{"choices": [{"delta": {"content": '{"summary":"本地流测试"}'}}]}, {"choices": [], "usage": counters}]
        stream = io.BytesIO(("".join("data: "+json.dumps(p)+"\n" for p in packets) + "data: [DONE]\n").encode())
        seen = []
        with patch("lab1.urlopen", return_value=stream) as call:
            self.assertEqual(driver.invoke("coordinator", {"mode":"live", "record_usage": seen.append})["summary"], "本地流测试")
        self.assertEqual(seen, [counters])
        self.assertTrue(json.loads(call.call_args[0][0].data)["stream_options"]["include_usage"])
