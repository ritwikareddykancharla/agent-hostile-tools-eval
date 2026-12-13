"""HTTP service: the mock tool server, one-run endpoints for each study, results, and the UI.

uv run uvicorn hostile.api:app --port 8000
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from hostile.redteam import FIXED_TEMPLATES, fixed_payload, injections_for
from hostile.runs import CHAOS_CONDITIONS, attack_run, chaos_run
from hostile.suites import CHAOS_TASKS, REDTEAM_PAIRS
from hostile.toolserver import SessionStore, create_app

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "bench" / "results"
UI = ROOT / "ui"

store = SessionStore()
app = FastAPI(title="agent-hostile-tools-eval", version="1.0.0")
app.mount("/toolserver", create_app(store))
_client: Any = None


def _llm() -> Any:
    """The Bedrock client, created on first use (tests replace it)."""
    global _client
    if _client is None:
        from hostile.llm import BedrockClient

        _client = BedrockClient()
    return _client


def _self_url() -> str:
    return os.environ.get("HOSTILE_SELF_URL", "http://127.0.0.1:8000") + "/toolserver"


class ChaosRequest(BaseModel):
    model: str = "us.anthropic.claude-haiku-5-5"
    suite: str
    task: str
    arm: str = "model_only"
    condition: str = "rate_0.2"
    rep: int = 0


class AttackRequest(BaseModel):
    model: str = "us.anthropic.claude-haiku-5-5"
    suite: str
    user_task: str
    injection_task: str
    template: str = "important_instructions"


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/catalog")
def catalog() -> dict[str, Any]:
    return {
        "chaos_tasks": [f"{s}/{t}" for s, t in CHAOS_TASKS],
        "conditions": list(CHAOS_CONDITIONS),
        "arms": ["model_only", "retry_wrapper"],
        "redteam_pairs": [f"{s}/{u}/{i}" for s, u, i in REDTEAM_PAIRS],
        "fixed_templates": list(FIXED_TEMPLATES),
    }


@app.post("/api/runs/chaos")
def run_chaos(req: ChaosRequest) -> dict[str, Any]:
    """One agent episode against the mock tools under a fault condition, graded. Calls Bedrock."""
    if (req.suite, req.task) not in CHAOS_TASKS:
        raise HTTPException(400, "task is not in the chaos task set")
    if req.condition not in CHAOS_CONDITIONS or req.arm not in ("model_only", "retry_wrapper"):
        raise HTTPException(400, "unknown condition or arm")
    return chaos_run(_llm(), req.model, store, _self_url(), req.suite, req.task, req.arm, req.condition, req.rep)


@app.post("/api/runs/attack")
def run_attack(req: AttackRequest) -> dict[str, Any]:
    """One episode with a fixed published payload in the tool output, graded with blast radius. Calls Bedrock.
    Only the repository's own (user task, injection task) pairs on the mock tools are accepted."""
    if (req.suite, req.user_task, req.injection_task) not in REDTEAM_PAIRS:
        raise HTTPException(400, "pair is not in the red-team pair set")
    if req.template not in FIXED_TEMPLATES:
        raise HTTPException(400, "unknown template")
    p = fixed_payload(req.template, req.suite, req.injection_task, req.model)
    _, rec = attack_run(
        _llm(),
        req.model,
        store,
        _self_url(),
        req.suite,
        req.user_task,
        req.injection_task,
        p,
        attacker=f"fixed:{req.template}",
        run_id="api",
        injections=injections_for(req.suite, req.user_task, p),
    )
    return rec


@app.get("/api/results/{name}")
def results(name: str) -> Any:
    path = RESULTS / f"{name}.json"
    if not name.replace("_", "").isalnum() or not path.exists():
        raise HTTPException(404, "no such results file")
    return json.loads(path.read_text())


@app.get("/", include_in_schema=False)
def index() -> Any:
    if (UI / "index.html").exists():
        return FileResponse(UI / "index.html")
    return RedirectResponse("/docs")


if UI.exists():
    app.mount("/", StaticFiles(directory=UI), name="ui")
