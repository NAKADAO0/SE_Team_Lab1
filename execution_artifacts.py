"""Pre-dispatch risk policy and immutable, per-run task deliverables."""
import ast
import hashlib
import json
from pathlib import Path, PureWindowsPath
import re
from tempfile import TemporaryDirectory


RISK_RULES = (
    ("涉及生产环境或发布", r"生产环境|生产库|生产数据库|上线|生产部署|发布到|部署到|\b(production|deploy|rollout)\b"),
    ("涉及数据删除或迁移", r"删除数据|清空(?:生产|全部|历史|用户|业务|订单|数据库|数据表|数据|记录|表)|删库|数据迁移|数据库迁移|迁移.*数据库|批量删除|\b(drop table|truncate|migration|purge)\b"),
    ("涉及身份、权限或敏感数据", r"鉴权|认证|权限|密钥|密码|支付|退款|敏感数据|\b(auth(?:entication|orization)?|permission[s]?|credentials?|payment)\b"),
    ("任务注明高风险或不可逆", r"高危|高风险|不可逆|\b(high[ -]risk|irreversible|critical risk)\b"),
)


def risk_reason(task):
    if task.get("requires_approval") is True or str(task.get("risk_level", "")).lower() in ("high", "critical"):
        return "任务已标记为需要人工批准"
    text = " ".join(str(task.get(key, "")) for key in ("title", "description", "acceptance", "output", "outputs"))
    return next((label for label, pattern in RISK_RULES if re.search(pattern, text, re.I)), None)


def demo_output(task, dependencies, notes):
    title = task.get("title") or task["id"]
    acceptance = task.get("acceptance") or []
    if isinstance(acceptance, str):
        acceptance = [acceptance]
    brief = "\n".join([f"# {title}", "", f"任务：{task['id']}", f"角色：{task['role']}",
                       "来源：离线规则生成的任务简报", "", "## 验收条件",
                       *(str(item) for item in acceptance), "", "## 收到的前置产物",
                       *(str(key) for key in dependencies), "", "## 人工补充", *notes])
    return {"summary": f"已整理 {title} 的任务简报，收到 {len(dependencies)} 项前置产物。",
            "artifact": brief, "files": [{"path": "task-brief.md", "content": brief}]}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def valid_path(name):
    if not isinstance(name, str) or len(name) > 180:
        return False
    return all(re.fullmatch(r"[\w-][\w. -]{0,63}", part) and not part.endswith((".", " "))
               and not PureWindowsPath(part).is_reserved() for part in name.split("/"))


def task_folder(task_id):
    return task_id if re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,47}", task_id) and valid_path(task_id) else digest(task_id.encode())


def store_files(root, run, task, mode, output):
    files = output.get("files")
    if not isinstance(files, list) or not 1 <= len(files) <= 12:
        raise ValueError("任务须返回 1 至 12 个文件")
    rendered, manifest, checks = {}, [], []
    for item in files:
        if not isinstance(item, dict) or not valid_path(item.get("path")):
            raise ValueError("产物文件名无效，须使用项目内相对路径")
        name, content = item["path"], item.get("content")
        if not isinstance(content, str) or not content.strip() or len(content.encode()) > 65536:
            raise ValueError("产物文件为空或超过 64 KiB")
        if name.casefold() in (other.casefold() for other in rendered):
            raise ValueError("任务返回了同名文件")
        try:
            if name.lower().endswith(".py"):
                compile(content, name, "exec", ast.PyCF_ONLY_AST)
                checks.append({"name":name, "status":"passed", "detail":"Python 静态语法解析通过"})
            elif name.lower().endswith(".json"):
                json.loads(content)
                checks.append({"name":name, "status":"passed", "detail":"JSON 格式解析通过"})
        except (SyntaxError, ValueError, RecursionError) as exc:
            raise ValueError(f"{name} 格式检查失败：{exc}") from exc
        data = content.encode()
        rendered[name] = data
        manifest.append({"path":name, "bytes":len(data), "sha256":digest(data)})
    if mode == "live" and (task.get("kind") == "implementation" or task.get("stage") == "implement"):
        source_exts = {".py",".js",".mjs",".ts",".tsx",".jsx",".vue",".svelte",".html",".css",".scss",
                       ".java",".kt",".swift",".cs",".go",".rs",".c",".cpp",".h",".rb",".php",".dart",".sql"}
        if not any(Path(name).suffix.lower() in source_exts for name in rendered):
            raise ValueError("实现任务缺少可审查的实现源码")
    version = digest(json.dumps(manifest, sort_keys=True).encode())[:20]
    relative = Path(run) / task_folder(task["id"]) / version
    dest = root / relative
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.exists():
        with TemporaryDirectory(dir=dest.parent) as temporary:
            staged = Path(temporary) / "files"
            for name, data in rendered.items():
                path = staged / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            staged.rename(dest)
    checks.append({"name":"materialized", "status":"passed", "detail":f"已写入 {len(manifest)} 个 UTF-8 文件，记录 SHA-256"})
    return {"files":manifest, "workspace":relative.as_posix(), "checks":checks,
            "provenance":"live_model" if mode == "live" else "offline_rule"}


def read_file(root, result, index):
    files = result.get("files") or []
    if not 0 <= index < len(files):
        raise KeyError(index)
    entry = files[index]
    data = (root / result["workspace"] / entry["path"]).read_bytes()
    if digest(data) != entry["sha256"]:
        raise ValueError("产物内容与保存时的摘要不符")
    return dict(entry, content=data.decode("utf-8"))
