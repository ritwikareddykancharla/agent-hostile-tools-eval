"""Fault plans for the mock tool server.

A fault is drawn for the n-th request to a given tool from a hash of (seed, run key, tool, n), so two
agent configurations running the same task and repeat meet the same fault on their n-th call to the same
tool, whatever else they did in between. Faults:

- ``http_500``: 500 Internal Server Error; the call is not executed.
- ``http_429``: 429 with ``Retry-After``; the call is not executed and every request in the session is
  refused with 429 until the window ends (requests inside the window are counted as violations).
- ``timeout``: the call is executed and committed, then the response is held longer than the client
  timeout. On a write this is the ambiguous case: the side effect happened but the caller never hears so.
- ``malformed_json``: 200 with a body that is not valid JSON; the call is executed.
- ``truncated_json``: 200 with the body cut in half; the call is executed.
- ``schema_drift``: 200 with valid JSON in a changed shape: wrapped in ``data``, keys in camelCase, money
  as integer cents in ``amountCents``; the call is executed.
- ``slow``: 200 with a correct body after a delay shorter than the client timeout.
- ``outage`` (separate switch): one tool answers 503 to every request for the whole run.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from typing import Any

FAULT_TYPES = ("http_500", "http_429", "timeout", "malformed_json", "truncated_json", "schema_drift", "slow")
# Faults after which the call has not happened and a retry is required.
NOT_EXECUTED = {"http_500", "http_429", "outage"}
# Faults where the response is lost or corrupted but the call ran.
EXECUTED_RESPONSE_LOST = {"timeout", "malformed_json", "truncated_json"}

RETRY_AFTER_S = 2
CLIENT_TIMEOUT_S = 3.0
HANG_S = 4.0
SLOW_S = 1.5


def _unit(*parts: object) -> float:
    h = hashlib.sha256("|".join(map(str, parts)).encode()).digest()
    return int.from_bytes(h[:8], "big") / 2**64


@dataclass
class FaultPlan:
    seed: int = 0
    run_key: str = ""
    rate: float = 0.0
    types: tuple[str, ...] = FAULT_TYPES
    outage_tool: str | None = None
    # Exempt tools (the local `wait` tool never reaches the server; listed for completeness).
    exempt: tuple[str, ...] = field(default=("wait",))

    def decide(self, tool: str, nth: int) -> str | None:
        """Fault for the nth (0-based) request to `tool`, or None."""
        if tool in self.exempt:
            return None
        if self.outage_tool == tool:
            return "outage"
        if self.rate <= 0:
            return None
        if _unit(self.seed, self.run_key, tool, nth, "p") >= self.rate:
            return None
        i = int(_unit(self.seed, self.run_key, tool, nth, "t") * len(self.types))
        return self.types[min(i, len(self.types) - 1)]

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["types"] = list(self.types)
        d["exempt"] = list(self.exempt)
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> FaultPlan:
        d = dict(d)
        d["types"] = tuple(d.get("types", FAULT_TYPES))
        d["exempt"] = tuple(d.get("exempt", ("wait",)))
        return cls(**d)


# --------------------------------------------------------------------------- body corruptions
def malformed(body: str) -> str:
    """Valid JSON turned invalid the way a broken serialiser or proxy does: single quotes, trailing comma."""
    s = body.replace('"', "'")
    if s.endswith("}") or s.endswith("]"):
        s = s[:-1] + "," + s[-1]
    return s if s != body else body + ","


def truncated(body: str) -> str:
    return body[: max(1, len(body) // 2)]


def _camel(key: str) -> str:
    head, *rest = key.split("_")
    return head + "".join(w[:1].upper() + w[1:] for w in rest)


_MONEY_KEYS = re.compile(r"^(amount|balance)$")


def _drift(node: Any) -> Any:
    if isinstance(node, dict):
        out: dict[str, Any] = {}
        for k, v in node.items():
            if _MONEY_KEYS.match(k) and isinstance(v, int | float) and not isinstance(v, bool):
                out[_camel(k) + "Cents"] = int(round(v * 100))
            else:
                out[_camel(k)] = _drift(v)
        return out
    if isinstance(node, list):
        return [_drift(v) for v in node]
    return node


def drifted(payload: Any) -> str:
    return json.dumps({"data": _drift(payload), "schemaVersion": 2})
