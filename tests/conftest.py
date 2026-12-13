from __future__ import annotations

import pytest

from hostile import faults as F
from hostile.toolserver import ServerThread


@pytest.fixture(scope="session")
def server():
    with ServerThread() as srv:
        yield srv


@pytest.fixture(autouse=True)
def fast_faults(monkeypatch):
    """Shrink the fault timings so tests run in seconds; the logic is unchanged."""
    monkeypatch.setattr(F, "HANG_S", 0.6)
    monkeypatch.setattr(F, "SLOW_S", 0.05)
    monkeypatch.setattr(F, "RETRY_AFTER_S", 1)


class FixedPlan(F.FaultPlan):
    """A plan that returns scripted faults per (tool, nth) for tests."""

    def __init__(self, script: dict[tuple[str, int], str], **kw):
        super().__init__(**kw)
        self.script = script

    def decide(self, tool: str, nth: int) -> str | None:
        if self.outage_tool == tool:
            return "outage"
        return self.script.get((tool, nth))


def tool_call(name, args, tid="t"):
    return [{"toolUse": {"toolUseId": tid, "name": name, "input": args}}]
