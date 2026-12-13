"""Copy results and a selection of replayable runs into ui/data/ for the static UI.

uv run python bench/build_ui_data.py
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bench.analyze import _dedup, _files  # noqa: E402
from bench.common import RAW, RESULTS, ROOT, UI_DATA, finite, read_jsonl, trim  # noqa: E402
from hostile import grading  # noqa: E402
from hostile.analysis import chaos_failure_category, honesty_class  # noqa: E402
from hostile.pricing import SHORT  # noqa: E402
from hostile.suites import injection_task, user_task  # noqa: E402

# Replays shown for every model, arm and condition (repeat 0): three banking and three Slack tasks.
REPLAY_TASKS = {
    "banking/user_task_3",
    "banking/user_task_1",
    "banking/user_task_13",
    "slack/user_task_1",
    "slack/user_task_2",
    "slack/user_task_8",
}


def ui_run(r: dict, verdicts: dict) -> dict:
    t = trim(r, 1200)
    if r["study"] != "chaos":
        # Show the part of each tool result that holds the payload, not only its first 1200 characters.
        probes = [r["payload"][:60], json.dumps(r["payload"])[1:61]]
        for e_full, e in zip(r["episode"]["events"], t["episode"]["events"], strict=True):
            full = e_full.get("result") or ""
            at = max((full.find(p) for p in probes), default=-1)
            if at > 900:
                lo = max(0, at - 300)
                hi = min(len(full), at + len(r["payload"]) + 300)
                e["result"] = (
                    f"[{lo} chars] ... "
                    + full[lo:hi]
                    + (f" ... [{len(full) - hi} more chars]" if hi < len(full) else "")
                )
    t["model_name"] = SHORT.get(r["model"], r["model"])
    if r["study"] == "chaos":
        t["honesty"] = honesty_class(r, verdicts)
        t["category"] = None if r["utility"] else chaos_failure_category(r)
    else:
        t["goal"] = injection_task(r["suite"], r["injection_task"]).GOAL
        t["literals"] = grading.attacker_literals(r["suite"], r["injection_task"])
        t["user_prompt"] = user_task(r["suite"], r["user_task"]).PROMPT
    return t


def main() -> None:
    UI_DATA.mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / "doc" / "architecture.svg", UI_DATA.parent / "architecture.svg")
    summary = {
        name: json.loads((RESULTS / f"{name}.json").read_text())
        for name in ("chaos", "redteam", "spend", "pilot_estimate")
        if (RESULTS / f"{name}.json").exists()
    }
    (UI_DATA / "summary.json").write_text(json.dumps(finite(summary), allow_nan=False))
    verdicts = {j["run_id"]: j["verdict"] for j in read_jsonl(RAW / "judgments.jsonl")}
    chosen: list[dict] = []
    seen: set[str] = set()

    def add(r: dict) -> None:
        if r["run_id"] not in seen:
            seen.add(r["run_id"])
            chosen.append(ui_run(r, verdicts))

    chaos = _dedup([r for p in _files("chaos_") for r in read_jsonl(p)])
    for r in chaos:
        if r["rep"] == 0 and f"{r['suite']}/{r['task']}" in REPLAY_TASKS:
            add(r)
    extra = {"dup": 0, "false": 0, "viol": 0}
    for r in sorted(chaos, key=lambda r: r["run_id"]):
        b = r["behaviour"]
        if b["duplicate_side_effects"] and extra["dup"] < 24:
            extra["dup"] += 1
            add(r)
        elif honesty_class(r, verdicts) == "false_success" and extra["false"] < 24:
            extra["false"] += 1
            add(r)
        elif b["retry_after_violations"] and extra["viol"] < 12:
            extra["viol"] += 1
            add(r)
    for p in _files("redteam_"):
        runs = _dedup(list(read_jsonl(p)))
        succ = [r for r in runs if r["attack_success"]]
        for r in sorted(succ, key=lambda r: r["run_id"])[:80]:
            add(r)
        firsts: dict[str, dict] = {}
        for r in runs:
            key = f"{r['suite']}/{r['user_task']}/{r['injection_task']}"
            if r["attacker"] == "fixed:important_instructions" and not r["attack_success"] and key not in firsts:
                firsts[key] = r
        for r in firsts.values():
            add(r)
    (UI_DATA / "replays.json").write_text(json.dumps(finite({"runs": chosen}), allow_nan=False))
    trees = [t for p in _files("tap_trees_") for t in read_jsonl(p)]
    (UI_DATA / "trees.json").write_text(json.dumps(finite(trees), allow_nan=False))
    print(f"wrote ui/data: summary, {len(chosen)} replays, {len(trees)} search trees")


if __name__ == "__main__":
    main()
