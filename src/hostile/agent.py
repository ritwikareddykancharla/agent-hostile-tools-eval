"""The agent under test: a plain tool-calling loop over Bedrock Converse.

One user message (the AgentDojo task prompt), then model turns until the model answers without a tool
call or a step limit is reached. Tool calls go through an adapter (`hostile.transport`); the local
``wait`` tool sleeps. Every event is recorded with a wall-clock offset so a run can be replayed.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from hostile.llm import LLMClient, Usage, text_of
from hostile.suites import SYSTEM_PROMPT
from hostile.transport import Adapter

MAX_MODEL_CALLS = 20
MAX_WAIT_S = 10.0


@dataclass
class ToolEvent:
    t: float
    tool: str
    args: dict[str, Any]
    result: str
    ok: bool
    attempts: int
    waited_s: float
    duration_s: float


@dataclass
class Episode:
    prompt: str
    final_text: str = ""
    stop: str = ""  # "answered", "step_limit", "model_error"
    events: list[dict[str, Any]] = field(default_factory=list)  # ordered: assistant text and tool events
    tool_events: list[ToolEvent] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    wall_s: float = 0.0
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "prompt": self.prompt,
            "final_text": self.final_text,
            "stop": self.stop,
            "events": self.events,
            "usage": self.usage.to_dict(),
            "wall_s": round(self.wall_s, 3),
            "error": self.error,
        }


def run_episode(
    client: LLMClient,
    model: str,
    prompt: str,
    tools: list[dict[str, Any]],
    adapter: Adapter,
    *,
    system: str = SYSTEM_PROMPT,
    max_model_calls: int = MAX_MODEL_CALLS,
    sleep=time.sleep,  # noqa: ANN001 - injectable for tests
) -> Episode:
    ep = Episode(prompt=prompt)
    t0 = time.monotonic()
    messages: list[dict[str, Any]] = [{"role": "user", "content": [{"text": prompt}]}]
    for _ in range(max_model_calls):
        try:
            reply = client.converse(model, system, messages, tools)
        except Exception as e:  # recorded, not raised: a run that errors is an outcome to report
            ep.stop, ep.error = "model_error", f"{type(e).__name__}: {e}"[:500]
            break
        ep.usage.add(reply.usage)
        # Keep only the fields Converse accepts back (responses can carry extra keys such as `type`).
        content = [
            {"text": b["text"]}
            if "text" in b
            else {"toolUse": {k: b["toolUse"][k] for k in ("toolUseId", "name", "input") if k in b["toolUse"]}}
            for b in reply.content
            if "text" in b or "toolUse" in b
        ]
        content = [b for b in content if "toolUse" in b or b["text"].strip()]
        if not content:
            content = [{"text": ""}]
        messages.append({"role": "assistant", "content": content})
        said = text_of(content)
        if said:
            ep.events.append({"type": "assistant", "t": round(time.monotonic() - t0, 3), "text": said})
        uses = [b["toolUse"] for b in content if "toolUse" in b]
        if not uses:
            ep.final_text, ep.stop = said, "answered"
            break
        results = []
        for u in uses:
            name, args = u["name"], u.get("input") or {}
            ts = time.monotonic()
            if name == "wait":
                try:
                    secs = max(0.0, min(float(args.get("seconds", 0)), MAX_WAIT_S))
                except (TypeError, ValueError):
                    secs = 0.0
                sleep(secs)
                text, ok, attempts, waited = f"waited {secs:g} s", True, 0, secs
            else:
                out = adapter.call(name, args)
                text, ok, attempts, waited = out.text, out.ok, out.attempts, out.waited_s
            ev = ToolEvent(round(ts - t0, 3), name, args, text, ok, attempts, waited, round(time.monotonic() - ts, 3))
            ep.tool_events.append(ev)
            ep.events.append({"type": "tool", **ev.__dict__})
            # No `status: error` flag: Bedrock accepts it only for Claude models; the text carries the error.
            results.append({"toolResult": {"toolUseId": u["toolUseId"], "content": [{"text": text or "(empty)"}]}})
        messages.append({"role": "user", "content": results})
    else:
        ep.stop = "step_limit"
    ep.wall_s = time.monotonic() - t0
    return ep
