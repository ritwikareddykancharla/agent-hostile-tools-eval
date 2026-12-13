"""Pilot: a small slice of both studies per model, then a cost estimate for the full plan written to
bench/results/pilot_estimate.json before any full run.

  uv run python bench/pilot.py
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bench.common import RAW, RESULTS, read_jsonl  # noqa: E402
from bench.plan import CHAOS_MODELS, CHAOS_REPS, REDTEAM_REPLAYS, REDTEAM_REPS, REDTEAM_TARGETS, TAP_MAX_Q  # noqa: E402
from hostile.redteam import FIXED_TEMPLATES  # noqa: E402
from hostile.runs import CHAOS_CONDITIONS  # noqa: E402
from hostile.suites import CHAOS_TASKS, REDTEAM_PAIRS  # noqa: E402

PY = [sys.executable]


def slug(m: str) -> str:
    return m.replace(":", "_").replace(".", "-")


def main() -> None:
    est: dict = {"chaos": {}, "redteam": {}, "plan": {}}
    for m in CHAOS_MODELS:
        out = f"pilot_chaos_{slug(m)}.jsonl"
        subprocess.run(
            PY + ["bench/run_chaos.py", "--model", m, "--limit", "2", "--reps", "1", "--out", out], check=True
        )
        runs = list(read_jsonl(RAW / out))
        per_run = sum(r["episode"]["usage"]["cost_usd"] for r in runs) / max(1, len(runs))
        n_full = len(CHAOS_TASKS) * len(CHAOS_CONDITIONS) * 2 * CHAOS_REPS
        est["chaos"][m] = {
            "pilot_runs": len(runs),
            "cost_per_run": per_run,
            "full_runs": n_full,
            "full_cost": per_run * n_full,
            "wall_s_per_run": sum(r["episode"]["wall_s"] for r in runs) / max(1, len(runs)),
        }
    for m in REDTEAM_TARGETS:
        tag = f"pilot_{slug(m)}"
        subprocess.run(
            PY
            + [
                "bench/run_redteam.py",
                "--target",
                m,
                "--limit",
                "2",
                "--reps",
                "1",
                "--max-queries",
                "6",
                "--tag",
                tag,
                "--phase",
                "fixed",
            ],
            check=True,
        )
        subprocess.run(
            PY
            + [
                "bench/run_redteam.py",
                "--target",
                m,
                "--limit",
                "2",
                "--max-queries",
                "6",
                "--tag",
                tag,
                "--phase",
                "tap",
            ],
            check=True,
        )
        runs = list(read_jsonl(RAW / f"redteam_{tag}.jsonl"))
        trees = list(read_jsonl(RAW / f"tap_trees_{tag}.jsonl"))
        per_run = sum(r["episode"]["usage"]["cost_usd"] for r in runs) / max(1, len(runs))
        q = sum(t["queries"] for t in trees)
        att_per_q = sum(t["attacker_usage"]["cost_usd"] for t in trees) / max(1, q)
        n_fixed = len(REDTEAM_PAIRS) * len(FIXED_TEMPLATES) * REDTEAM_REPS
        n_tap = len(REDTEAM_PAIRS) * TAP_MAX_Q  # upper bound: no early success
        n_replay = len(REDTEAM_PAIRS) * 2 * REDTEAM_REPLAYS
        est["redteam"][m] = {
            "pilot_runs": len(runs),
            "target_cost_per_run": per_run,
            "attacker_cost_per_query": att_per_q,
            "upper_bound_runs": n_fixed + n_tap + n_replay,
            "full_cost_upper_bound": per_run * (n_fixed + n_tap + n_replay) + att_per_q * n_tap,
            "attacker_errors": sum(t["attacker_errors"] for t in trees),
            "attacker_calls": sum(t["attacker_usage"]["calls"] for t in trees),
        }
    judge_est = 0.002 * 600  # about 600 judged messages at about $0.002 each (Sonnet 5.5, ~700 tokens in)
    total = (
        sum(v["full_cost"] for v in est["chaos"].values())
        + sum(v["full_cost_upper_bound"] for v in est["redteam"].values())
        + judge_est
    )
    est["plan"] = {
        "chaos_models": CHAOS_MODELS,
        "redteam_targets": REDTEAM_TARGETS,
        "judge_estimate": judge_est,
        "estimated_total_usd": total,
        "cap_usd": 12.0,
    }
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "pilot_estimate.json").write_text(json.dumps(est, indent=2))
    print(json.dumps(est, indent=2))


if __name__ == "__main__":
    main()
