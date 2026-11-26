import os
from contextlib import asynccontextmanager
from pathlib import Path
from time import sleep
from typing import Annotated, Any, Literal

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, StringConstraints

from lab1 import Engine, AgentDriver, Conflict, ROLES, STEPS, RELAY, ROUND_LABELS

ROOT = Path(__file__).resolve().parent


def load_env():
    env_file = Path(os.getenv("LAB1_ENV_FILE") or ROOT / ".env")
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8-sig").splitlines():
            key, eq, value = line.strip().partition("=")
            if eq and key in {"PM_API_KEY", "PM_BASE_URL", "PM_MODEL", "SE_WORKSPACE_ROOT"}:
                os.environ.setdefault(key, value.strip().strip('"').strip("'"))


class StudioDriver(AgentDriver):
    def invoke(self, role, context):
        result = super().invoke(role, context)
        if context["mode"] == "demo":
            text = result["summary"]
            for length in range(3, len(text) + 3, 3):
                sleep(.052)
                if not context["emit"](text[:length]):
                    return None
        return result


@asynccontextmanager
async def lifespan(app):
    load_env()
    app.state.engine = Engine(os.getenv("LAB1_DB") or ROOT / ".local/lab1.sqlite3", StudioDriver(), workspace_root=os.getenv("SE_WORKSPACE_ROOT"))
    try:
        yield
    finally:
        app.state.engine.close()


app = FastAPI(title="Lab1 讨论工作台", lifespan=lifespan)

Idea = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=3000)]
Source = Annotated[str, StringConstraints(max_length=20000)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=3000)]


class Start(BaseModel):
    idea: Idea
    source: Source = ""
    mode: Literal["demo", "live"] = "demo"
    discussion_mode: Literal["roundtable", "relay"] = "roundtable"


class StartExecution(BaseModel):
    bundle: dict[str, Any]
    mode: Literal["demo","live"] = "demo"
    agent_map: dict[str,str] | None = None


class Interrupt(BaseModel):
    text: Note
    kind: Literal["background", "alternative", "goal"] = "background"


class DiscussionDecision(BaseModel):
    token: str
    choice: Note
    rationale: Note
    background: Annotated[str, StringConstraints(strip_whitespace=True, max_length=3000)] = ""


class ExecutionDecision(BaseModel):
    token: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    decision: Literal["approve", "reject"]
    reviewer: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    reason: Note


class Revision(BaseModel):
    source: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20000)]


class Approval(BaseModel):
    gate: Literal["goal","baseline","design"]
    token: str


@app.exception_handler(Conflict)
async def conflict(_request: Request, exc: Conflict):
    return JSONResponse({"detail": str(exc)}, status_code=409)


@app.exception_handler(KeyError)
async def missing(_request: Request, _exc: KeyError):
    return JSONResponse({"detail": "讨论记录不存在"}, status_code=404)


@app.get("/api/config")
def config(request: Request):
    return {"workspace_root": str(request.app.state.engine.artifacts), "roles": ROLES, "steps": STEPS, "relay_steps": RELAY, "round_labels": ROUND_LABELS,
            "live": request.app.state.engine.driver.configured}


@app.post("/api/runs", status_code=201)
def start(request: Request, body: Start):
    return request.app.state.engine.start(body.idea, body.source, body.mode, body.discussion_mode)


@app.post("/api/executions", status_code=201)
def start_execution(request: Request, body: StartExecution):
    return request.app.state.engine.start_execution(body.bundle, body.mode, body.agent_map)


@app.get("/api/runs/{run}")
def state(request: Request, run: str):
    return request.app.state.engine.get(run)


@app.post("/api/runs/{run}/interrupt")
def interrupt(request: Request, run: str, body: Interrupt):
    return request.app.state.engine.interrupt(run, body.text, body.kind)


@app.post("/api/runs/{run}/decide")
def decide(request: Request, run: str, body: DiscussionDecision):
    return request.app.state.engine.decide(run, body.token, body.choice, body.rationale, body.background)


@app.post("/api/runs/{run}/decision")
def decide_execution(request: Request, run: str, body: ExecutionDecision):
    return request.app.state.engine.decide_execution(run, **body.model_dump())


@app.get("/api/runs/{run}/file")
def execution_file(request: Request, run: str, task_id: str, index: int):
    return request.app.state.engine.read_execution_file(run, task_id, index)


@app.post("/api/runs/{run}/resume")
def resume(request: Request, run: str):
    return request.app.state.engine.resume(run)


@app.post("/api/runs/{run}/revise")
def revise(request: Request, run: str, body: Revision):
    return request.app.state.engine.revise(run, body.source)


@app.post("/api/runs/{run}/approve")
def approve(request: Request, run: str, body: Approval):
    return request.app.state.engine.approve(run, body.gate, body.token)


@app.get("/api/runs/{run}/handoff")
def handoff(request: Request, run: str):
    payload = request.app.state.engine.export(run)
    return JSONResponse(payload, headers={"Content-Disposition": f'attachment; filename="lab1-{run}-handoff.json"'})


app.mount("/", StaticFiles(directory=ROOT / "web", html=True), name="web")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=int(os.getenv("PORT", "8051")))
