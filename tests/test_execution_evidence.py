from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
from unittest import TestCase

from lab1 import AgentDriver, Conflict, Engine
from test_lab2_runtime import example


def settled(engine, run):
    deadline = monotonic() + 3
    while monotonic() < deadline:
        state = engine.get(run)
        if state["status"] != "running":
            return state
        sleep(.01)
    raise AssertionError("Execution never settled")


class ExecutionEvidenceTest(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.db = self.root / "runs.sqlite3"
        self.driver = AgentDriver()
        self.driver.configured = True
        self.engine = Engine(self.db, self.driver)
        self.addCleanup(self.engine.close)
        self.bundle = example()

    def gate(self):
        self.bundle["plan"]["tasks"][0]["title"] = "迁移生产数据库"
        return self.engine.start_execution(self.bundle, "demo")["id"]

    def test_no_dispatch_before_approval_and_receipt_survives_restart(self):
        seen = []
        original = self.driver.invoke
        def record(role, context):
            seen.append((context["task"]["id"], context["human_notes"]))
            return original(role, context)
        self.driver.invoke = record
        run = self.gate()
        state = settled(self.engine, run)
        self.assertEqual(state["status"], "awaiting_approval")
        self.assertEqual(seen, [])
        self.assertEqual(state["pending_gate"]["tasks"][0]["task_id"], "T-1")
        self.engine.interrupt(run, "使用脱敏副本")
        with self.assertRaises(Conflict):
            self.engine.resume(run)
        gate = self.engine.get(run)["pending_gate"]
        self.engine.decide_execution(run, gate["token"], "approve", "Lin", "已确认回滚安排")
        done = settled(self.engine, run)
        self.assertEqual(done["status"], "done", done["error"])
        self.assertTrue(all("使用脱敏副本" in notes for _, notes in seen))
        with self.assertRaises(Conflict):
            self.engine.decide_execution(run, gate["token"], "approve", "Lin", "重试")
        reopened = Engine(self.db)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.get(run)["decisions"][0]["reviewer"], "Lin")
        evidence = reopened.read_execution_file(run, "T-1", 0)
        self.assertIn("迁移生产数据库", evidence["content"])
        self.assertEqual(done["results"]["T-1"]["files"][0]["sha256"], evidence["sha256"])

    def test_rejected_run_remains_terminal(self):
        run = self.gate()
        gate = settled(self.engine, run)["pending_gate"]
        self.engine.decide_execution(run, gate["token"], "reject", "Lin", "缺少回滚方案")
        for mutate in (lambda: self.engine.interrupt(run, "继续"), lambda: self.engine.resume(run)):
            with self.assertRaises(Conflict):
                mutate()
        self.assertEqual(self.engine.get(run)["results"], {})

    def test_intervention_invalidates_approval_for_inflight_batch(self):
        entered, release = Event(), Event()
        original = self.driver.invoke
        self.bundle["plan"]["tasks"][2]["description"] = "核对高风险数据迁移"
        def controlled(role, context):
            if context["task"]["id"] == "T-3":
                entered.set()
                release.wait(3)
            return original(role, context)
        self.driver.invoke = controlled
        run = self.engine.start_execution(self.bundle, "demo")["id"]
        state = settled(self.engine, run)
        self.assertEqual(set(state["results"]), {"T-1", "T-2"})
        token = state["pending_gate"]["token"]
        self.engine.decide_execution(run, token, "approve", "Lin", "已检查")
        try:
            self.assertTrue(entered.wait(2))
            self.engine.interrupt(run, "更换为备份环境")
            self.engine.resume(run)
            again = settled(self.engine, run)
            self.assertEqual(again["status"], "awaiting_approval")
            self.assertNotEqual(again["pending_gate"]["token"], token)
            self.assertNotIn("T-3", again["results"])
        finally:
            release.set()

    def test_live_source_passes_to_successor_and_bad_output_fails(self):
        seen = {}
        def invoke(role, ctx):
            tid = ctx["task"]["id"]
            seen[tid] = ctx
            return {"summary":"worker", "artifact":"implementation", "files":[
                {"path":tid + ".py", "content":"def version():\n    return 1\n"}]}
        self.driver.invoke = invoke
        run = self.engine.start_execution(self.bundle, "live")["id"]
        state = settled(self.engine, run)
        self.assertEqual(state["status"], "done", state["error"])
        result = state["results"]["T-1"]
        self.assertEqual(result["provenance"], "live_model")
        self.assertEqual(result["checks"][0]["status"], "passed")
        source = self.engine.read_execution_file(run, "T-1", 0)
        self.assertEqual(source["content"], seen["T-3"]["dependency_files"]["T-1"][0]["content"])
        for bad in ({"path":"../escape.py", "content":"x=1"}, {"path":"bad.py", "content":"def ("}):
            self.driver.invoke = lambda *_: {"summary":"bad", "artifact":"bad", "files":[bad]}
            failed = settled(self.engine, self.engine.start_execution(self.bundle, "live")["id"])
            self.assertEqual(failed["status"], "failed")
            self.assertFalse(failed["results"])
