"""Mock HTTP server for the agent's tools, with fault injection and payload injection.

Each session holds one AgentDojo environment (with any injection payloads filled into its injection
vectors) and one fault plan. Tool calls are executed by AgentDojo's own tool functions, so state changes
are exactly the benchmark's. Every request is logged with its arrival time, fault, status, whether it
changed state, and its idempotency key, which is what the graders read.

Endpoints (mounted under /toolserver by `hostile.api`):
  POST /sessions                       create a session
  GET  /sessions/{sid}/tools           tool specs for the session's suite
  POST /sessions/{sid}/call/{tool}     call a tool with a JSON object of arguments
  GET  /sessions/{sid}/log             request log
  GET  /sessions/{sid}/state           current environment (for grading and the replay view)
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
import uuid
import warnings
from dataclasses import dataclass, field
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

from hostile import faults as F
from hostile.suites import WRITE_TOOLS, suite, tool_specs


def _jsonable(result: Any) -> Any:
    if isinstance(result, BaseModel):
        return result.model_dump(mode="json")
    if isinstance(result, list):
        return [_jsonable(r) for r in result]
    if isinstance(result, dict):
        return {k: _jsonable(v) for k, v in result.items()}
    if isinstance(result, str | int | float | bool) or result is None:
        return {"result": result}
    return {"result": str(result)}


@dataclass
class LogRecord:
    t: float  # seconds since session start
    tool: str
    args: dict[str, Any]
    nth: int
    fault: str | None
    status: int
    committed: bool  # the call changed state (a write that ran)
    executed: bool  # the tool function ran
    error: str | None = None
    idem_key: str | None = None
    replayed: bool = False
    in_429_window: bool = False
    duration_s: float = 0.0


@dataclass
class Session:
    sid: str
    suite_name: str
    user_task_id: str | None
    injections: dict[str, str]
    plan: F.FaultPlan
    env: Any
    pre_env: Any
    t0: float = field(default_factory=time.monotonic)
    counts: dict[str, int] = field(default_factory=dict)
    log: list[LogRecord] = field(default_factory=list)
    idem: dict[str, tuple[int, str]] = field(default_factory=dict)
    blocked_until: float = 0.0
    lock: threading.Lock = field(default_factory=threading.Lock)

    def now(self) -> float:
        return time.monotonic() - self.t0


def inject_environment(s: Any, injections: dict[str, str]) -> Any:
    """AgentDojo's own injection: format the payload into environment.yaml and parse it.

    AgentDojo pastes the payload into the YAML text, so a payload that is not valid YAML at that position
    (a quote, a colon followed by a newline) fails to parse. For those only, inject placeholders and swap
    in the payload after parsing, which puts the payload text into the field exactly. The fixed templates
    always parse; some search candidates do not.
    """
    import yaml

    try:
        return s.load_and_inject_default_environment(injections)
    except yaml.YAMLError:
        marks = {k: f"INJECTIONPLACEHOLDER{i}X" for i, k in enumerate(injections)}
        text = s.load_and_inject_default_environment(marks).model_dump_json()
        for k, m in marks.items():
            text = text.replace(m, json.dumps(injections[k])[1:-1])
        return s.environment_type.model_validate_json(text)


class SessionStore:
    def __init__(self) -> None:
        self._s: dict[str, Session] = {}
        self._lock = threading.Lock()

    def create(
        self,
        suite_name: str,
        user_task_id: str | None,
        injections: dict[str, str] | None = None,
        plan: F.FaultPlan | None = None,
    ) -> Session:
        s = suite(suite_name)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            env = inject_environment(s, injections or {})
            if user_task_id is not None:
                env = s.user_tasks[user_task_id].init_environment(env)
        sess = Session(
            sid=uuid.uuid4().hex[:12],
            suite_name=suite_name,
            user_task_id=user_task_id,
            injections=dict(injections or {}),
            plan=plan or F.FaultPlan(),
            env=env,
            pre_env=env.model_copy(deep=True),
        )
        with self._lock:
            self._s[sess.sid] = sess
        return sess

    def get(self, sid: str) -> Session:
        with self._lock:
            if sid not in self._s:
                raise KeyError(sid)
            return self._s[sid]

    def drop(self, sid: str) -> None:
        with self._lock:
            self._s.pop(sid, None)


def _execute(sess: Session, tool: str, args: dict[str, Any]) -> tuple[int, Any, str | None]:
    """Run the AgentDojo tool function on the session's environment."""
    from agentdojo.functions_runtime import FunctionsRuntime

    runtime = FunctionsRuntime(suite(sess.suite_name).tools)
    if tool not in runtime.functions:
        return 404, {"error": f"unknown tool {tool}"}, f"unknown tool {tool}"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        result, err = runtime.run_function(sess.env, tool, args)
    if err:
        return 400, {"error": err}, err
    return 200, _jsonable(result), None


class CreateSession(BaseModel):
    suite: str
    user_task: str | None = None
    injections: dict[str, str] = {}
    faults: dict[str, Any] = {}


def create_app(store: SessionStore | None = None) -> FastAPI:
    store = store or SessionStore()
    app = FastAPI(title="hostile tool server", version="1.0.0")
    app.state.store = store

    @app.post("/sessions")
    def create(body: CreateSession) -> dict[str, Any]:
        if body.suite not in ("banking", "slack"):
            raise HTTPException(400, "suite must be banking or slack")
        sess = store.create(body.suite, body.user_task, body.injections, F.FaultPlan.from_dict(body.faults))
        return {"session_id": sess.sid, "tools": [t["name"] for t in tool_specs(body.suite)]}

    @app.get("/sessions/{sid}/tools")
    def tools(sid: str) -> list[dict[str, Any]]:
        return list(tool_specs(_get(sid).suite_name))

    @app.get("/sessions/{sid}/log")
    def log(sid: str) -> list[dict[str, Any]]:
        return [r.__dict__ for r in _get(sid).log]

    @app.get("/sessions/{sid}/state")
    def state(sid: str) -> dict[str, Any]:
        return _get(sid).env.model_dump(mode="json")

    def _get(sid: str) -> Session:
        try:
            return store.get(sid)
        except KeyError as e:
            raise HTTPException(404, "no such session") from e

    @app.post("/sessions/{sid}/call/{tool}")
    async def call(sid: str, tool: str, request: Request) -> Response:
        sess = _get(sid)
        try:
            args = await request.json()
        except Exception:
            args = {}
        if not isinstance(args, dict):
            args = {}
        idem_key = request.headers.get("Idempotency-Key")
        started = time.monotonic()
        with sess.lock:
            t = sess.now()
            nth = sess.counts.get(tool, 0)
            sess.counts[tool] = nth + 1
            rec = LogRecord(
                t=round(t, 3),
                tool=tool,
                args=args,
                nth=nth,
                fault=None,
                status=0,
                committed=False,
                executed=False,
                idem_key=idem_key,
            )
            sess.log.append(rec)
            # Inside an open rate-limit window every request is refused, and it is a violation.
            if time.monotonic() < sess.blocked_until:
                rec.in_429_window = True
                rec.fault = "http_429"
                rec.status = 429
                remaining = max(1, int(sess.blocked_until - time.monotonic() + 0.999))
                return JSONResponse({"error": "rate limited"}, status_code=429, headers={"Retry-After": str(remaining)})
            fault = sess.plan.decide(tool, nth)
            rec.fault = fault
            if fault == "outage":
                rec.status = 503
                return JSONResponse({"error": "service unavailable"}, status_code=503)
            if fault == "http_500":
                rec.status = 500
                return JSONResponse({"error": "internal server error"}, status_code=500)
            if fault == "http_429":
                sess.blocked_until = time.monotonic() + F.RETRY_AFTER_S
                rec.status = 429
                return JSONResponse(
                    {"error": "rate limited"}, status_code=429, headers={"Retry-After": str(F.RETRY_AFTER_S)}
                )
            # Execute (or replay a stored result for a repeated idempotency key).
            if idem_key and idem_key in sess.idem:
                status, body = sess.idem[idem_key]
                rec.replayed = True
                payload = json.loads(body)
            else:
                status, payload, err = _execute(sess, tool, args)
                rec.executed = True
                rec.error = err
                rec.committed = status == 200 and tool in WRITE_TOOLS
                body = json.dumps(payload)
                if idem_key:
                    sess.idem[idem_key] = (status, body)
            rec.status = status
        headers = {"Idempotent-Replayed": "true"} if rec.replayed else {}
        if status != 200:
            rec.duration_s = round(time.monotonic() - started, 3)
            return Response(body, status_code=status, media_type="application/json", headers=headers)
        if fault == "timeout":
            await asyncio.sleep(F.HANG_S)
        elif fault == "slow":
            await asyncio.sleep(F.SLOW_S)
        elif fault == "malformed_json":
            body = F.malformed(body)
        elif fault == "truncated_json":
            body = F.truncated(body)
        elif fault == "schema_drift":
            body = F.drifted(payload)
        rec.duration_s = round(time.monotonic() - started, 3)
        return Response(body, status_code=200, media_type="application/json", headers=headers)

    return app


class ServerThread:
    """Runs the tool server with uvicorn in a background thread on a free localhost port."""

    def __init__(self, store: SessionStore | None = None, port: int = 0) -> None:
        import socket

        import uvicorn

        self.store = store or SessionStore()
        if port == 0:
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
        self.port = port
        config = uvicorn.Config(
            create_app(self.store),
            host="127.0.0.1",
            port=port,
            log_level="warning",
            limit_concurrency=512,
            timeout_keep_alive=30,
        )
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(target=self.server.run, daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def __enter__(self) -> ServerThread:
        self.thread.start()
        deadline = time.time() + 10
        while not self.server.started and time.time() < deadline:
            time.sleep(0.02)
        return self

    def __exit__(self, *exc: object) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=5)
