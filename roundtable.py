"""Roundtable proposals and traceable human design decisions."""
from copy import deepcopy


PANEL = ("product", "planner", "developer", "tester", "delivery")
ROUND_LABELS = ("设定议题", "第一轮 · 独立立场", "第二轮 · 交叉回应", "主管汇总", "需求草案", "独立评审")
# Each participant responds to a different perspective on the same snapshot.
PEER = dict(zip(PANEL, ("tester", "developer", "product", "delivery", "planner")))

POSITIONS = {
    "product": "建议按核心用户路径分步试运行，以便及早收集反馈。",
    "planner": "各功能有依赖，分步开放前需要约定每步的验收与回退条件。",
    "developer": "建议先在集成环境完成全部关联功能，再统一开放，减少切换成本。",
    "tester": "每次开放都要验证异常和回退；统一开放则要先完成跨模块回归。",
    "delivery": "分步试用可缩小故障影响，统一开放则只需一次上线协调。",
}
RESPONSES = {
    "product": "接受测试提出的回归要求，建议先对试用群体验证核心路径，再扩大范围。",
    "planner": "开发担心切换成本；若采用分步试用，应在同一版本中控制开放范围。",
    "developer": "产品希望尽早反馈；试运行可行，但需要可回退的入口和额外验证。",
    "tester": "交付关注故障影响；两种开放方式都应覆盖关联功能并留下验收记录。",
    "delivery": "规划要求分步验收；分批开放需要负责人分别确认，统一开放只设一次确认。",
}


def demo_contribution(ctx, role):
    title = next((r["id"] for r in ctx["candidate"]["requirements"]), ctx["idea"][:30])
    if ctx.get("stage") == "positions":
        return {"summary": f"围绕 {title}，{POSITIONS[role]}"}
    if ctx.get("stage") == "relay":
        previous = ctx["discussion"][-1]["text"]
        return {"summary": f"接续上一步「{previous[-45:]}」：围绕 {title}，{POSITIONS[role]}"}
    if ctx.get("stage") == "responses":
        ref = next(m for m in ctx["peer_posts"] if m["actor"] == PEER[role])
        return {"summary": f"回应「{ref['text'][:100]}」：{RESPONSES[role]}", "responds_to": [ref["id"]]}
    if ctx.get("stage") == "synthesis":
        options = [
            {"title": "按核心用户路径分步试运行", "benefit": "更早获得使用反馈，控制首批影响范围", "cost": "需要分批验收和回退入口"},
            {"title": "关联功能完成回归后统一开放", "benefit": "只需组织一次验收与上线", "cost": "首批反馈较晚，单次发布范围更大"},
        ]
        disagreements = []
        alternatives = [n["text"] for n in ctx["contributions"] if n["kind"] == "alternative"]
        options.extend({"title": note, "benefit": "负责人补充的备选思路。", "cost": "需由团队评估实施条件。"}
                       for note in dict.fromkeys(alternatives))
        if len(ctx["candidate"]["requirements"]) > 1 or alternatives:
            disagreements.append({"question": "首期功能采用哪种开放策略？", "major": True,
                                  "options": options, "recommendation": "结合试用人群和回退能力决定开放方式。"})
        return {"summary": "已比较产品、开发与测试观点。各方同意以可复核的验收记录作为开放条件。"
                           + ("开放节奏有分歧，请负责人裁决。" if disagreements else "现有资料尚无需要单独裁决的重大分歧。"),
                "proposal": {"agreements": ["开放前需要记录核心路径与异常路径的验收结果。"], "issues": disagreements}}
    return None


def validate_proposal(data):
    def nonempty(value):
        return isinstance(value, str) and bool(value.strip())
    if not isinstance(data, dict) or not isinstance(data.get("agreements"), list) or not isinstance(data.get("issues"), list):
        raise ValueError("missing proposal")
    if not all(nonempty(item) for item in data["agreements"]):
        raise ValueError("invalid agreement")
    for issue in data["issues"]:
        if (not isinstance(issue, dict) or not nonempty(issue.get("question")) or type(issue.get("major")) is not bool
                or not nonempty(issue.get("recommendation")) or not isinstance(issue.get("options"), list)
                or len(issue["options"]) < 2):
            raise ValueError("invalid issue")
        for option in issue["options"]:
            if not isinstance(option, dict) or not all(nonempty(option.get(k)) for k in ("title", "benefit", "cost")):
                raise ValueError("invalid option")
    return deepcopy(data)


def apply_decisions(spec, decisions):
    # Preserve human-approved rules across agent rewrites and manual draft revisions.
    result = deepcopy(spec)
    items = result["design_items"]
    for decision in decisions:
        record = {"id": decision["id"], "kind": "rule", "requirement_ids": [],
                  "description": f"{decision['question']} 人工裁决：{decision['choice']}。依据：{decision['rationale']}"}
        items[:] = [i for i in items if i["id"] != record["id"]]
        items.append(record)
    return result
