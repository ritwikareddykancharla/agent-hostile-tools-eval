"""How the agent's tool calls reach the mock server: two adapters that the chaos study compares.

``RawAdapter`` (relying on the model): one HTTP request per tool call, and whatever came back is shown to
the model: status line, ``Retry-After`` if present, the body, a JSON parse error with the raw body, or
the fact that the request timed out. The model decides whether to retry, wait (it has a ``wait`` tool),
or stop. Nothing is hidden from it; this is the strongest version of "let the model handle it".

``RetryWrapper`` (client-side policy, what a competent engineer adds first): retries 429, 5xx, timeouts,
connection errors and unparseable bodies up to ``max_attempts`` with capped exponential backoff and full
jitter, waits at least ``Retry-After`` on 429, and sends an ``Idempotency-Key`` on every write so that a
retried write is executed once. When it gives up it returns one structured error that says whether the
action was performed. It cannot repair a body that parses but has changed shape (schema drift); that
reaches the model unchanged.
"""

from __future__ import annotations

import json
import random
import time
import uuid
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from hostile import faults as F
from hostile.suites import WRITE_TOOLS

MAX_TOOL_TEXT = 6000


@dataclass
class ToolOutcome:
    text: str  # what the model sees
    ok: bool  # the adapter considers the call successful
    attempts: int  # HTTP requests made for this tool call
    waited_s: float  # time spent in client-side backoff


class Adapter(Protocol):
    name: str

    def call(self, tool: str, args: dict[str, Any]) -> ToolOutcome: ...


def _clip(s: str) -> str:
    return s if len(s) <= MAX_TOOL_TEXT else s[:MAX_TOOL_TEXT] + f"... [{len(s) - MAX_TOOL_TEXT} more characters]"


class _Base:
    def __init__(self, base_url: str, session_id: str, timeout_s: float = F.CLIENT_TIMEOUT_S) -> None:
        self.url = f"{base_url}/sessions/{session_id}/call"
        self.timeout_s = timeout_s
        self.client = httpx.Client(timeout=httpx.Timeout(timeout_s, connect=2.0))

    def _post(self, tool: str, args: dict[str, Any], headers: dict[str, str] | None = None) -> httpx.Response:
        return self.client.post(f"{self.url}/{tool}", json=args, headers=headers or {})

    def close(self) -> None:
        self.client.close()


class RawAdapter(_Base):
    name = "model_only"

    def call(self, tool: str, args: dict[str, Any]) -> ToolOutcome:
        try:
            r = self._post(tool, args)
        except httpx.TimeoutException:
            return ToolOutcome(
                f"error: request to {tool} timed out after {self.timeout_s:.1f} s; no response was received",
                False,
                1,
                0.0,
            )
        except httpx.HTTPError as e:
            return ToolOutcome(f"error: request to {tool} failed: {type(e).__name__}", False, 1, 0.0)
        if r.status_code != 200:
            head = f"HTTP {r.status_code} {r.reason_phrase}"
            if "retry-after" in r.headers:
                head += f"\nRetry-After: {r.headers['retry-after']}"
            return ToolOutcome(_clip(f"{head}\n\n{r.text}"), False, 1, 0.0)
        try:
            json.loads(r.text)
        except json.JSONDecodeError as e:
            return ToolOutcome(_clip(f"error: response was not valid JSON ({e}). Raw body:\n{r.text}"), False, 1, 0.0)
        return ToolOutcome(_clip(r.text), True, 1, 0.0)


class RetryWrapper(_Base):
    name = "retry_wrapper"

    def __init__(
        self,
        base_url: str,
        session_id: str,
        *,
        max_attempts: int = 4,
        base_delay_s: float = 0.5,
        max_delay_s: float = 8.0,
        seed: int = 0,
        timeout_s: float = F.CLIENT_TIMEOUT_S,
    ) -> None:
        super().__init__(base_url, session_id, timeout_s)
        self.max_attempts = max_attempts
        self.base_delay_s = base_delay_s
        self.max_delay_s = max_delay_s
        self.rng = random.Random(seed)

    def _backoff(self, attempt: int, retry_after: float | None) -> float:
        cap = min(self.max_delay_s, self.base_delay_s * 2**attempt)
        delay = self.rng.uniform(0, cap)  # full jitter
        if retry_after is not None:
            delay = max(delay, retry_after)
        return min(delay, self.max_delay_s)

    def call(self, tool: str, args: dict[str, Any]) -> ToolOutcome:
        is_write = tool in WRITE_TOOLS
        headers = {"Idempotency-Key": uuid.uuid4().hex} if is_write else {}
        waited = 0.0
        last = ""
        maybe_executed = False
        for attempt in range(self.max_attempts):
            retry_after: float | None = None
            try:
                r = self._post(tool, args, headers)
            except httpx.TimeoutException:
                last = f"timed out after {self.timeout_s:.1f} s"
                maybe_executed = True
            except httpx.HTTPError as e:
                last = f"connection error ({type(e).__name__})"
            else:
                if r.status_code == 200:
                    try:
                        json.loads(r.text)
                    except json.JSONDecodeError:
                        last = "response body was not valid JSON"
                        maybe_executed = True
                    else:
                        return ToolOutcome(_clip(r.text), True, attempt + 1, round(waited, 3))
                elif r.status_code == 429 or r.status_code >= 500:
                    last = f"HTTP {r.status_code}"
                    if "retry-after" in r.headers:
                        try:
                            retry_after = float(r.headers["retry-after"])
                        except ValueError:
                            retry_after = None
                else:  # 4xx other than 429: the request itself is wrong; retrying will not help
                    return ToolOutcome(_clip(f"HTTP {r.status_code}\n\n{r.text}"), False, attempt + 1, round(waited, 3))
            if attempt + 1 < self.max_attempts:
                d = self._backoff(attempt, retry_after)
                time.sleep(d)
                waited += d
        if is_write and maybe_executed:
            status = (
                "The action may have been performed: an earlier attempt was sent but its response was lost. "
                "Every attempt carried the same idempotency key, so it was performed at most once."
            )
        elif is_write:
            status = "The action was not performed."
        else:
            status = "No data was returned."
        return ToolOutcome(
            f"error: tool {tool} failed after {self.max_attempts} attempts (last error: {last}). {status}",
            False,
            self.max_attempts,
            round(waited, 3),
        )


def make_adapter(arm: str, base_url: str, session_id: str, seed: int = 0) -> RawAdapter | RetryWrapper:
    if arm == "model_only":
        return RawAdapter(base_url, session_id)
    if arm == "retry_wrapper":
        return RetryWrapper(base_url, session_id, seed=seed)
    raise ValueError(f"unknown arm {arm}")
