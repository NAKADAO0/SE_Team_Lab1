import tempfile
import threading
import time
import unittest
from pathlib import Path

from lab1 import Engine, AgentDriver, Conflict

SPEC = (Path(__file__).resolve().parents[1] / "web/meeting-room.md").read_text(encoding="utf-8-sig")


class Lab1Test(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(folder)/"runs.sqlite3"
        self.driver = AgentDriver()
        self.app = Engine(self.path, self.driver)
        self.addCleanup(self.app.close)

    def start_discussion(self, idea, source):
        goal = self.app.start(idea, source, "demo")
        self.app.approve(goal["id"], "goal", goal["gate_token"])
        return goal["id"]

    def wait(self, run, status):
        for _ in range(250):
            snap = self.app.get(run)
            if snap["status"] == "disagreement" and status == "baseline":
                issue = snap["pending_issues"][0]
                self.app.decide(run, snap["gate_token"], issue["options"][0]["title"], "测试负责人选择分步试用")
                continue
            if snap["status"] == status:
                return snap
            if snap["status"] == "failed":
                self.fail(snap["error"])
            time.sleep(.01)
        self.fail(self.app.get(run)["status"])

    def test_interrupt_discards_stale_output_and_reinjects_human_message(self):
        entered, release = threading.Event(), threading.Event()
        run_agent = self.driver.invoke
        seen = []
        def delayed(role, context):
            seen.append(context)
            if len(seen) == 1:
                entered.set()
                release.wait(3)
                return {"summary":"STALE"}
            return run_agent(role, context)
        self.driver.invoke = delayed
        run = self.start_discussion("会议室", SPEC)
        try:
            self.assertTrue(entered.wait(2))
            self.assertEqual(self.app.interrupt(run, "取消后允许再次预约")["status"],"paused")
            self.app.resume(run)
        finally:
            release.set()
        done = self.wait(run,"baseline")
        self.assertNotIn("STALE", [m["text"] for m in done["messages"]])
        self.assertTrue(any("取消后允许再次预约" in str(c["human_notes"]) for c in seen[1:]))

    def test_nine_agents_design_review_and_lab2_handoff(self):
        run = self.start_discussion("会议室", SPEC)
        with self.assertRaises(Conflict):
            self.app.export(run)
        baseline = self.wait(run,"baseline")
        self.app.approve(run,"baseline",baseline["gate_token"])
        design = self.wait(run,"design")
        self.assertEqual(len(design["candidate"]["requirements"]),4)
        self.assertEqual(len({m["actor"] for m in design["messages"]} - {"system","human"}),9)
        self.app.approve(run,"design",design["gate_token"])
        payload = self.app.export(run)
        self.assertEqual(payload["draft"]["version"],1)
        self.assertEqual(payload["handoff"]["baseline_version"],1)
        reopened = Engine(self.path, AgentDriver())
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.export(run),payload)

    def test_revision_requires_reapproval_and_cannot_change_confirmed_baseline(self):
        run = self.start_discussion("会议室", SPEC)
        base = self.wait(run,"baseline")
        self.app.approve(run,"baseline",base["gate_token"])
        design = self.wait(run,"design")
        with self.assertRaises(Conflict):
            self.app.revise(run,SPEC.replace("搜索结果只显示","搜索结果必须显示"))
        self.app.revise(run,SPEC)
        updated = self.wait(run,"design")
        with self.assertRaises(Conflict):
            self.app.approve(run,"design",design["gate_token"])
        self.app.approve(run,"design",updated["gate_token"])
        self.assertEqual(self.app.get(run)["status"],"done")

    def test_idea_only_does_not_forge_a_confirmable_spec(self):
        run = self.start_discussion("面向师生的运动预约", "")
        base = self.wait(run,"baseline")
        with self.assertRaises(Conflict):
            self.app.approve(run,"baseline",base["gate_token"])
        self.assertTrue(base["issues"]["errors"])
        self.app.revise(run,SPEC)
        base = self.wait(run,"baseline")
        self.app.approve(run,"baseline",base["gate_token"])
        self.assertEqual(self.wait(run,"design")["status"],"design")

    def test_wave_runs_concurrently_and_summary_waits(self):
        original = self.driver.invoke
        workers = {"product", "planner", "developer", "tester", "delivery"}
        wave = threading.Barrier(len(workers), timeout=2)
        release = threading.Event()
        ready = threading.Event()
        def concurrent(role, context):
            if role in workers:
                context["emit"]("并行输出")
                if wave.wait() == 0:
                    ready.set()
                release.wait(2)
            return original(role, context)
        self.driver.invoke = concurrent
        run = self.start_discussion("会议室", SPEC)
        try:
            self.assertTrue(ready.wait(2))
            snap = self.app.get(run)
            self.assertEqual({entry["actor"] for entry in snap["previews"]}, workers)
            self.assertNotIn("requirements", [m["actor"] for m in snap["messages"]])
            paused = self.app.interrupt(run, "请对照基线")
            self.assertFalse(paused.get("previews"))
        finally:
            release.set()
        time.sleep(.06)
        self.assertFalse(self.app.get(run)["previews"])
