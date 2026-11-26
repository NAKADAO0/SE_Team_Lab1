import unittest
from lab2_runtime import compile_bundle, BundleError


def example():
    tasks = [
        {"id":"T-1", "title":"后端", "role":"backend", "stage":"implement", "depends_on":[]},
        {"id":"T-2", "title":"前端", "role":"frontend", "stage":"implement", "depends_on":[]},
        {"id":"T-3", "title":"验证", "role":"qa", "stage":"verify", "depends_on":[{"task_id":"T-1"},"T-2"]},
    ]
    return {
        "status":"confirmed","plan_id":"PLAN-X","revision":1,
        "plan":{"plan_id":"PLAN-X","revision":1,"tasks":tasks},
        "confirmation":{"revision":1,"execution_plan_id":"EX-X"},
        "execution":{"compiled":True,"plan_id":"PLAN-X","revision":1,"execution_plan_id":"EX-X",
                     "nodes":["T-1","T-2","T-3"],"edges":[{"from":"T-1","to":"T-3"},{"from":"T-2","to":"T-3"}],
                     "batches":[["T-1","T-2"],["T-3"]],
                     "config":{"max_concurrency":2,"role_capacity":{"backend":1,"frontend":1,"qa":1}}},
    }


class Lab2AdapterTests(unittest.TestCase):
    def test_two_tasks_can_share_an_agent_type_but_have_distinct_ids(self):
        result = compile_bundle(example(), {"qa":"reviewer"})
        self.assertEqual(result["batches"], [["T-1","T-2"],["T-3"]])
        self.assertEqual(result["nodes"]["T-1"]["agent"], "developer")
        self.assertEqual(result["nodes"]["T-2"]["agent"], "developer")
        self.assertEqual(result["nodes"]["T-3"]["agent"], "reviewer")

    def test_rejects_unsafe_schedule_and_stale_confirmation(self):
        def reverse(b): b["execution"]["batches"].reverse()
        def capacity(b): b["execution"]["config"]["max_concurrency"]=1
        def stale(b): b["confirmation"]["execution_plan_id"]="old"
        def duplicate(b): b["execution"]["batches"][0].append("T-1")
        def tamper(b): b["execution"]["edges"].pop()
        for mutate in (reverse, capacity, stale, duplicate, tamper):
            with self.subTest(mutate=mutate):
                bundle=example(); mutate(bundle)
                with self.assertRaises(BundleError):
                    compile_bundle(bundle)


class Lab2EngineTests(unittest.TestCase):
    def test_execution_dispatches_exact_batches_and_passes_predecessor_artifacts(self):
        import tempfile
        import time
        from pathlib import Path
        from lab1 import Engine, AgentDriver
        with tempfile.TemporaryDirectory() as folder:
            driver = AgentDriver()
            engine = Engine(Path(folder)/"runs.db", driver)
            self.addCleanup(engine.close)
            seen = {}
            original = driver.invoke
            def record(role,context):
                seen[context["task"]["id"]] = (role,context["dependency_results"])
                return original(role,context)
            driver.invoke = record
            run = engine.start_execution(example(), "demo")["id"]
            for _ in range(200):
                state = engine.get(run)
                if state["status"] in {"done","failed"}:
                    break
                time.sleep(.01)
            self.assertEqual(state["status"],"done",state["error"])
            self.assertEqual(set(state["results"]),{"T-1","T-2","T-3"})
            self.assertEqual(set(seen["T-3"][1]),{"T-1","T-2"})
            self.assertEqual(seen["T-3"][0],"tester")
