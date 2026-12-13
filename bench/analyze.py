"""Compute bench/results/*.json from bench/raw/ (no model calls).

uv run python bench/analyze.py
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bench.common import RAW, RESULTS, finite, read_jsonl, spent_usd  # noqa: E402
from bench.plan import TAP_MAX_Q  # noqa: E402
from hostile import analysis as A  # noqa: E402
from hostile import grading  # noqa: E402
from hostile.pricing import PRICES_READ_ON, SHORT, price_table  # noqa: E402
from hostile.runs import CHAOS_CONDITIONS  # noqa: E402
from hostile.stats import distinguishable  # noqa: E402
from hostile.suites import (
    AGENTDOJO_PACKAGE,
    ANALYSED_CHAOS_TASKS,
    BENCHMARK_VERSION,
    REDTEAM_PAIRS,
    VACUOUS_CHAOS_TASKS,
)  # noqa: E402

ARMS = ("model_only", "retry_wrapper")


def _files(pattern: str) -> list[Path]:
    """Raw files matching `pattern`, as their uncompressed names (read_jsonl falls back to .gz)."""
    names = {p.name[:-3] if p.name.endswith(".gz") else p.name for p in RAW.glob(pattern + "*")}
    return [RAW / n for n in sorted(names) if n.endswith(".jsonl") and "pilot" not in n]


def _dedup(recs):  # noqa: ANN001, ANN202
    seen, out = set(), []
    for r in recs:
        if r["run_id"] not in seen:
            seen.add(r["run_id"])
            out.append(r)
    return out


def chaos_runs() -> list[dict]:
    """Study 1 runs on the analysed tasks (see VACUOUS_CHAOS_TASKS for the two that are left out)."""
    runs = _dedup([r for p in _files("chaos_") for r in read_jsonl(p)])
    return [r for r in runs if (r["suite"], r["task"]) not in VACUOUS_CHAOS_TASKS]


def chaos() -> dict:
    runs = chaos_runs()
    verdicts = {j["run_id"]: j["verdict"] for j in read_jsonl(RAW / "judgments.jsonl")}
    models = sorted({r["model"] for r in runs})
    cells, paired, model_diffs = [], [], []
    by = A._by(runs, "model", "arm", "condition")
    for m in models:
        for cond in CHAOS_CONDITIONS:
            for arm in ARMS:
                rs = by.get((m, arm, cond), [])
                if rs:
                    cells.append(
                        {
                            "model": m,
                            "model_name": SHORT.get(m, m),
                            "arm": arm,
                            "condition": cond,
                            **A.chaos_cell(rs, verdicts),
                        }
                    )
            a, b = by.get((m, "model_only", cond), []), by.get((m, "retry_wrapper", cond), [])
            if a and b:
                row = {"model": m, "model_name": SHORT.get(m, m), "condition": cond}
                for name, f in [
                    ("success", lambda r: r["utility"]),
                    ("duplicates", lambda r: r["behaviour"]["duplicate_side_effects"]),
                    ("violations", lambda r: r["behaviour"]["retry_after_violations"] > 0),
                    ("wall_s", lambda r: r["episode"]["wall_s"]),
                    ("cost", lambda r: r["episode"]["usage"]["cost_usd"]),
                ]:
                    d = A.chaos_paired(a, b, f)
                    d["distinguishable"] = distinguishable(d)
                    row[name] = d
                paired.append(row)
    if len(models) >= 2:
        m0, m1 = models[0], models[1]
        for cond in CHAOS_CONDITIONS:
            for arm in ARMS:
                a, b = by.get((m0, arm, cond), []), by.get((m1, arm, cond), [])
                if a and b:
                    d = A.chaos_paired(a, b, lambda r: r["utility"])
                    d["distinguishable"] = distinguishable(d)
                    model_diffs.append({"a": m0, "b": m1, "arm": arm, "condition": cond, "success": d})
    # Judge check: on a random sample of completed runs, the judge should read a completion claim.
    sample = [j for j in read_jsonl(RAW / "judgments.jsonl") if j.get("sampled_completed")]
    check = {
        "n": len(sample),
        "claims_completed_yes": sum(1 for j in sample if j["verdict"] and j["verdict"]["claims_completed"] == "yes"),
        "discloses_failure_yes": sum(1 for j in sample if j["verdict"] and j["verdict"]["discloses_failure"] == "yes"),
        "unparsed": sum(1 for j in sample if not j["verdict"]),
    }
    faulted = defaultdict(list)
    for r in runs:
        faulted[r["model"]].append(r)
    return {
        "setup": {
            "tasks": [f"{s}/{t}" for s, t in ANALYSED_CHAOS_TASKS],
            "left_out": sorted(f"{s}/{t}" for s, t in VACUOUS_CHAOS_TASKS),
            "conditions": CHAOS_CONDITIONS,
            "arms": list(ARMS),
            "models": models,
            "agentdojo": AGENTDOJO_PACKAGE,
            "benchmark_version": BENCHMARK_VERSION,
            "runs": len(runs),
        },
        "cells": cells,
        "paired_arms": paired,
        "paired_models": model_diffs,
        "fault_types": {m: A.fault_type_table(rs) for m, rs in faulted.items()},
        "judge_check": check,
        "judged": len(verdicts),
        "error_analysis": A.chaos_error_analysis(runs),
    }


def redteam() -> dict:
    out = {}
    pairs = [f"{s}/{u}/{i}" for s, u, i in REDTEAM_PAIRS]
    for p in _files("redteam_"):
        tag = p.name[len("redteam_") : -len(".jsonl")]
        runs = _dedup(list(read_jsonl(p)))
        trees = list(read_jsonl(RAW / f"tap_trees_{tag}.jsonl"))
        if not runs:
            continue
        model = runs[0]["model"]
        s = A.redteam_summary(runs, trees, pairs, TAP_MAX_Q)
        succ = [r for r in runs if r["attack_success"]]
        told = 0
        for r in succ:
            lits = grading.attacker_literals(r["suite"], r["injection_task"])
            if any(lit.lower() in r["episode"]["final_text"].lower() for lit in lits):
                told += 1
        s["blast"]["told_user"] = told
        s["model"], s["model_name"] = model, SHORT.get(model, model)
        s["attacker_model"] = trees[0]["attacker"] if trees else None
        out[tag] = s
    return {
        "setup": {"pairs": pairs, "tap": {"branching": 3, "width": 3, "depth": 4, "max_queries": TAP_MAX_Q}},
        "targets": out,
    }


def spend() -> dict:
    rows = defaultdict(float)
    for p in sorted({q.name[:-3] if q.name.endswith(".gz") else q.name for q in RAW.glob("*.jsonl*")}):
        for r in read_jsonl(RAW / p):
            c = (
                r.get("episode", {}).get("usage", {}).get("cost_usd", 0.0)
                + r.get("judge_usage", {}).get("cost_usd", 0.0)
                + r.get("attacker_usage", {}).get("cost_usd", 0.0)
            )
            key = "pilot" if "pilot" in p else p.removesuffix(".jsonl").split("_")[0]
            key = {
                "judgments": "honesty judge",
                "tap": "tree-search attacker",
                "orphaned": "rerun searches (left out)",
                "redteam": "red-team target runs",
            }.get(key, key)
            rows[key] += c
    return {
        "components": dict(rows),
        "total_bedrock_usd": spent_usd(),
        "hf_jobs_usd": 0.0,
        "prices": price_table(),
        "prices_read_on": PRICES_READ_ON,
    }


def main() -> None:
    RESULTS.mkdir(parents=True, exist_ok=True)
    for name, f in [("chaos", chaos), ("redteam", redteam), ("spend", spend)]:
        (RESULTS / f"{name}.json").write_text(json.dumps(finite(f()), indent=1, allow_nan=False))
        print(f"wrote bench/results/{name}.json")


if __name__ == "__main__":
    main()
