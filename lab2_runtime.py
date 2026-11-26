"""Validate and adapt Lab2 export bundles without changing the Lab2 contract."""
from collections import Counter
from copy import deepcopy

DEFAULT_AGENTS = {"backend":"developer", "frontend":"developer", "qa":"tester"}
KNOWN_AGENTS = {"coordinator","product","requirements","planner","developer","tester","delivery","reviewer","architect"}


class BundleError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise BundleError(message)


def compile_bundle(bundle, agent_map=None):
    require(isinstance(bundle, dict) and bundle.get("status") == "confirmed", "请导入 Lab2 确认后导出的 JSON 计划包")
    plan, execution, approval = (bundle.get(k) for k in ("plan","execution","confirmation"))
    require(all(isinstance(x, dict) for x in (plan,execution,approval)), "计划包缺少计划、编排或确认记录")
    pid, rev, eid = bundle.get("plan_id"), bundle.get("revision"), execution.get("execution_plan_id")
    require(isinstance(pid,str) and pid and type(rev) is int and rev >= 1 and isinstance(eid,str) and eid,
            "计划版本或执行计划编号不合法")
    require(execution.get("compiled") is True and
            approval.get("execution_plan_id") == eid and approval.get("revision") == rev and
            (plan.get("plan_id"),plan.get("revision")) == (pid,rev) and
            (execution.get("plan_id"),execution.get("revision")) == (pid,rev),
            "编排与确认快照不匹配")
    config = execution.get("config")
    require(isinstance(config,dict), "缺少计划并发配置")
    cap, quotas = config.get("max_concurrency"), config.get("role_capacity")
    require(type(cap) is int and 1 <= cap <= 10 and isinstance(quotas,dict), "导入运行支持 1–10 的全局并发")
    mapping = agent_map or {}
    require(isinstance(mapping,dict) and all(isinstance(v,str) and v in KNOWN_AGENTS for v in mapping.values()),
            "Agent 映射包含未注册的角色")
    tasks, batches, exported = (plan.get("tasks"),execution.get("batches"),execution.get("nodes"))
    require(isinstance(tasks,list) and 0 < len(tasks) <= 100 and isinstance(batches,list) and batches,
            "导入运行支持 1–100 个任务及非空批次")
    nodes = {}
    for task in tasks:
        require(isinstance(task,dict), "任务必须是对象")
        tid, role, stage = (task.get(k) for k in ("id","role","stage"))
        require(isinstance(tid,str) and tid and tid not in nodes and isinstance(role,str) and role,
                "任务 ID 重复、为空或角色缺失")
        require(stage is None or isinstance(stage,str), f"{tid} 的任务阶段格式无效")
        agent = (mapping.get(f"task:{tid}") or mapping.get(f"stage:{stage}") or mapping.get(role) or
                 ("delivery" if stage == "integrate" else DEFAULT_AGENTS.get(role)))
        require(agent in KNOWN_AGENTS, f"{tid} 的角色 {role} 未定义 Agent 映射")
        raw_deps = task.get("depends_on") or []
        require(isinstance(raw_deps,list), f"{tid} 的依赖必须是列表")
        deps = [item.get("task_id") if isinstance(item,dict) else item for item in raw_deps]
        require(all(isinstance(dep,str) and dep for dep in deps) and len(deps)==len(set(deps)), f"{tid} 的依赖无效")
        nodes[tid] = {"task":deepcopy(task),"agent":agent,"dependencies":deps}
    require(isinstance(exported,list) and all(isinstance(t,str) for t in exported)
            and sorted(exported)==sorted(nodes), "ExecutionPlan 与任务计划节点不一致")

    done, expected_edges = set(), set()
    for batch in batches:
        require(isinstance(batch,list) and 0 < len(batch) <= cap, "空批次或全局并发超限")
        require(all(isinstance(t,str) and t in nodes and t not in done for t in batch) and len(batch)==len(set(batch)),
                "批次存在未知或重复任务")
        counts = Counter(nodes[tid]["task"]["role"] for tid in batch)
        require(all(type(quotas.get(role)) is int and quotas[role] >= n for role,n in counts.items()), "批次超过角色并发容量")
        for tid in batch:
            deps = nodes[tid]["dependencies"]
            require(set(deps) <= done, f"{tid} 的前置依赖必须在更早批次完成")
            expected_edges.update((dep,tid) for dep in deps)
        done.update(batch)
    require(done == set(nodes),"批次未覆盖全部任务")

    edges = execution.get("edges")
    require(isinstance(edges,list) and all(isinstance(e,dict) and isinstance(e.get("from"),str) and isinstance(e.get("to"),str) for e in edges),
            "ExecutionPlan 的依赖边格式无效")
    require(len(edges)==len(expected_edges) and {(e["from"],e["to"]) for e in edges}==expected_edges,
            "ExecutionPlan 与任务计划的依赖边不一致")
    return {"plan_id":pid,"revision":rev,"id":eid,"batches":deepcopy(batches),"nodes":nodes,
            "product":deepcopy(plan.get("normalized_spec") or plan.get("spec") or {})}
