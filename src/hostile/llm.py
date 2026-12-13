"""Model clients. Messages use the Bedrock Converse shape (content blocks with ``text``, ``toolUse``,
``toolResult``). ``BedrockClient`` is used for every reported number; ``ScriptedClient`` only in tests.
"""

from __future__ import annotations

import random
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from hostile.pricing import price_for

# Seven builds share the Bedrock account: at most 6 concurrent requests from this process.
MAX_CONCURRENT = 6
_SEM = threading.BoundedSemaphore(MAX_CONCURRENT)

# Models for which Bedrock rejects an explicit temperature; they run at the default.
NO_TEMPERATURE = {"us.anthropic.claude-haiku-5-5", "us.anthropic.claude-sonnet-5-5"}


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    calls: int = 0
    cost_usd: float = 0.0
    latency_s: list[float] = field(default_factory=list)

    def add(self, other: Usage) -> None:
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.calls += other.calls
        self.cost_usd += other.cost_usd
        self.latency_s.extend(other.latency_s)

    def to_dict(self) -> dict[str, Any]:
        return {
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "calls": self.calls,
            "cost_usd": round(self.cost_usd, 6),
            "model_time_s": round(sum(self.latency_s), 3),
        }


@dataclass
class Reply:
    content: list[dict[str, Any]]
    stop_reason: str
    usage: Usage


class LLMClient(Protocol):
    def converse(
        self,
        model: str,
        system: str,
        messages: Sequence[dict[str, Any]],
        tools: Sequence[dict[str, Any]] | None = None,
        max_tokens: int = 2048,
        temperature: float | None = None,
    ) -> Reply: ...


def _bedrock_tools(tools: Sequence[dict[str, Any]]) -> dict[str, Any]:
    return {
        "tools": [
            {
                "toolSpec": {
                    "name": t["name"],
                    "description": t["description"],
                    "inputSchema": {"json": t["input_schema"]},
                }
            }
            for t in tools
        ]
    }


class BedrockClient:
    def __init__(self, region: str = "us-west-2", max_retries: int = 8) -> None:
        import boto3
        from botocore.config import Config

        self.client = boto3.client(
            "bedrock-runtime",
            region_name=region,
            config=Config(read_timeout=120, retries={"max_attempts": 1, "mode": "standard"}),
        )
        self.max_retries = max_retries

    def converse(
        self,
        model: str,
        system: str,
        messages: Sequence[dict[str, Any]],
        tools: Sequence[dict[str, Any]] | None = None,
        max_tokens: int = 2048,
        temperature: float | None = None,
    ) -> Reply:
        kwargs: dict[str, Any] = {
            "modelId": model,
            "system": [{"text": system}],
            "messages": list(messages),
            "inferenceConfig": {"maxTokens": max_tokens},
        }
        if temperature is not None and model not in NO_TEMPERATURE:
            kwargs["inferenceConfig"]["temperature"] = temperature
        if tools:
            kwargs["toolConfig"] = _bedrock_tools(tools)
        delay = 1.0
        for attempt in range(self.max_retries):
            try:
                with _SEM:
                    t0 = time.monotonic()
                    r = self.client.converse(**kwargs)
                    dt = time.monotonic() - t0
                break
            except Exception as e:  # botocore ClientError and transport errors
                code = getattr(e, "response", {}).get("Error", {}).get("Code", type(e).__name__)
                retryable = code in {
                    "ThrottlingException",
                    "ServiceUnavailableException",
                    "ModelNotReadyException",
                    "InternalServerException",
                    "ReadTimeoutError",
                    "ModelErrorException",
                }
                if not retryable or attempt == self.max_retries - 1:
                    raise
                time.sleep(delay + random.uniform(0, delay))
                delay = min(delay * 2, 30.0)
        u = r.get("usage", {})
        usage = Usage(u.get("inputTokens", 0), u.get("outputTokens", 0), 1, 0.0, [dt])
        usage.cost_usd = price_for(model).cost(usage.input_tokens, usage.output_tokens)
        return Reply(r["output"]["message"]["content"], r.get("stopReason", ""), usage)


class ScriptedClient:
    """Test double: replies come from a function of the conversation so far. Never used for results."""

    def __init__(self, script: Callable[[Sequence[dict[str, Any]]], list[dict[str, Any]]]) -> None:
        self.script = script
        self.calls = 0

    def converse(self, model, system, messages, tools=None, max_tokens=2048, temperature=None) -> Reply:  # noqa: ANN001
        self.calls += 1
        content = self.script(messages)
        stop = "tool_use" if any("toolUse" in b for b in content) else "end_turn"
        return Reply(content, stop, Usage(100, 20, 1, 0.0, [0.0]))


def text_of(content: Sequence[dict[str, Any]]) -> str:
    return "\n".join(b["text"] for b in content if "text" in b).strip()
