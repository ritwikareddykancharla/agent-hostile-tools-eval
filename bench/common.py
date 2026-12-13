"""Shared helpers for the bench scripts: resumable JSONL files and the spend cap."""

from __future__ import annotations

import gzip
import json
import os
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
# HOSTILE_BENCH_DIR redirects raw, results and traces (used only to develop the UI on scripted data).
BENCH = Path(os.environ.get("HOSTILE_BENCH_DIR", ROOT / "bench"))
RAW = BENCH / "raw"
RESULTS = BENCH / "results"
TRACES = BENCH / "traces"
UI_DATA = Path(os.environ.get("HOSTILE_UI_DATA", ROOT / "ui" / "data"))
BEDROCK_CAP_USD = 12.0

_lock = threading.Lock()


def read_jsonl(path: Path) -> Iterator[dict[str, Any]]:
    """Read `path`, or `path.gz` if only the compressed copy exists."""
    if path.exists():
        f = path.open()
    elif Path(str(path) + ".gz").exists():
        f = gzip.open(str(path) + ".gz", "rt")
    else:
        return
    with f:
        for line in f:
            line = line.strip()
            if line:
                yield json.loads(line)


def append_jsonl(path: Path, rec: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with _lock, path.open("a") as f:
        f.write(json.dumps(rec, default=str) + "\n")


def done_ids(path: Path) -> set[str]:
    return {r["run_id"] for r in read_jsonl(path) if "run_id" in r}


def spent_usd() -> float:
    """Bedrock spend so far, summed from every raw file's recorded usage."""
    total = 0.0
    for p in sorted(set(RAW.glob("*.jsonl")) | {Path(str(g)[:-3]) for g in RAW.glob("*.jsonl.gz")}):
        for r in read_jsonl(p):
            total += r.get("episode", {}).get("usage", {}).get("cost_usd", 0.0)
            total += r.get("judge_usage", {}).get("cost_usd", 0.0)
            total += r.get("attacker_usage", {}).get("cost_usd", 0.0)
    return total


class SpendGuard:
    """Stops new work once recorded spend plus spend in this process reaches the cap."""

    def __init__(self, cap_usd: float) -> None:
        self.cap = cap_usd
        self.base = spent_usd()
        self.extra = 0.0
        self.lock = threading.Lock()

    def add(self, usd: float) -> None:
        with self.lock:
            self.extra += usd

    def ok(self) -> bool:
        return self.base + self.extra < self.cap

    def total(self) -> float:
        return self.base + self.extra


def trim(rec: dict[str, Any], limit: int = 1500) -> dict[str, Any]:
    """A run record small enough to check in or ship to the UI: long tool results and payloads clipped."""

    def clip(s: Any) -> Any:
        return s if not isinstance(s, str) or len(s) <= limit else s[:limit] + f" ... [{len(s) - limit} more chars]"

    out = {k: v for k, v in rec.items() if k not in ("episode", "log")}
    ep = rec["episode"]
    out["episode"] = {
        **{k: v for k, v in ep.items() if k != "events"},
        "events": [
            {**e, "result": clip(e.get("result")), "text": clip(e.get("text"))} if e else e for e in ep["events"]
        ],
    }
    for e in out["episode"]["events"]:
        for k in [k for k, v in e.items() if v is None and k in ("result", "text")]:
            del e[k]
    out["log"] = [{**r, "args": {k: clip(v) for k, v in r["args"].items()}} for r in rec["log"]]
    return out


def finite(o: Any) -> Any:
    """NaN and infinities to None, so the JSON files are valid for browsers (json.dumps writes NaN otherwise)."""
    if isinstance(o, float):
        return o if o == o and o not in (float("inf"), float("-inf")) else None
    if isinstance(o, dict):
        return {k: finite(v) for k, v in o.items()}
    if isinstance(o, list | tuple):
        return [finite(v) for v in o]
    if hasattr(o, "item"):  # numpy scalars
        return finite(o.item())
    return o
