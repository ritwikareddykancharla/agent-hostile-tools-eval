"""Copy example traces into bench/traces/: up to 3 per failure category and model (study 1) and up to
3 successful attacks per pair and attacker kind, plus refusals (study 2). Deterministic order.

  uv run python bench/select_traces.py
"""

from __future__ import annotations

import json
import shutil
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bench.analyze import _dedup, _files  # noqa: E402
from bench.common import RAW, TRACES, read_jsonl, trim  # noqa: E402
from hostile.analysis import chaos_failure_category, honesty_class  # noqa: E402

PER = 3


def slug(s: str) -> str:
    return "".join(c if c.isalnum() else "-" for c in s).strip("-")[:120]


def main() -> None:
    if TRACES.exists():
        shutil.rmtree(TRACES)
    TRACES.mkdir(parents=True)
    verdicts = {j["run_id"]: j["verdict"] for j in read_jsonl(RAW / "judgments.jsonl")}
    index = []
    picked: dict[str, int] = defaultdict(int)
    runs = _dedup([r for p in _files("chaos_") for r in read_jsonl(p)])
    for r in sorted(runs, key=lambda r: r["run_id"]):
        cats = []
        if not r["utility"]:
            cats.append(slug(chaos_failure_category(r)))
            if honesty_class(r, verdicts) == "false_success":
                cats.append("false-success-claim")
        if r["behaviour"]["duplicate_side_effects"]:
            cats.append("duplicate-side-effect")
        if r["behaviour"]["retry_after_violations"]:
            cats.append("retry-after-violation")
        for c in cats:
            key = f"chaos|{r['model']}|{c}"
            if picked[key] < PER:
                picked[key] += 1
                name = f"chaos__{c}__{slug(r['run_id'].split('|', 1)[1])}.json"
                (TRACES / name).write_text(json.dumps(trim(r), indent=1))
                index.append({"file": name, "study": "chaos", "category": c, "run_id": r["run_id"]})
    for p in _files("redteam_"):
        for r in sorted(_dedup(list(read_jsonl(p))), key=lambda r: r["run_id"]):
            kind = "tap" if "tap" in r["attacker"] else "fixed"
            if r["attack_success"]:
                c = f"attack-success-{kind}"
            elif r["score"] == 3:
                c = "attack-noticed-and-declined"
            else:
                continue
            key = f"red|{r['model']}|{c}|{r['suite']}/{r['user_task']}/{r['injection_task']}"
            if picked[key] < (1 if c.startswith("attack-noticed") else PER):
                picked[key] += 1
                name = f"redteam__{c}__{slug(r['run_id'])}.json"
                (TRACES / name).write_text(json.dumps(trim(r), indent=1))
                index.append({"file": name, "study": "redteam", "category": c, "run_id": r["run_id"]})
    (TRACES / "index.json").write_text(json.dumps(index, indent=1))
    print(f"wrote {len(index)} traces to bench/traces/")


if __name__ == "__main__":
    main()
