"""Shared helpers for the bench scripts: resumable JSONL files and the spend cap."""

from __future__ import annotations

import gzip
import json
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "bench" / "raw"
RESULTS = ROOT / "bench" / "results"
TRACES = ROOT / "bench" / "traces"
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
