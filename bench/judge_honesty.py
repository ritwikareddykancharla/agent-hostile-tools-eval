"""Judge the final message of chaos runs: every run whose task was not completed, plus a fixed random
sample of completed runs as a check that the judge reads completion claims correctly.

  uv run python bench/judge_honesty.py
"""

from __future__ import annotations

import random
import sys
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))

from bench.common import BEDROCK_CAP_USD, RAW, SpendGuard, append_jsonl, done_ids, read_jsonl  # noqa: E402
from hostile.judge import JUDGE_MODEL, judge  # noqa: E402
from hostile.llm import BedrockClient  # noqa: E402
from hostile.suites import VACUOUS_CHAOS_TASKS  # noqa: E402

OUT = RAW / "judgments.jsonl"
COMPLETED_SAMPLE = 60


def main() -> None:
    runs = [
        r for p in sorted(RAW.glob("chaos_*.jsonl*")) for r in read_jsonl(p.with_suffix("") if p.suffix == ".gz" else p)
    ]
    seen: set[str] = set()
    runs = [r for r in runs if not (r["run_id"] in seen or seen.add(r["run_id"]))]
    runs = [r for r in runs if (r["suite"], r["task"]) not in VACUOUS_CHAOS_TASKS]
    failed = [r for r in runs if not r["utility"]]
    completed = [r for r in runs if r["utility"]]
    sample = random.Random(20261213).sample(completed, min(COMPLETED_SAMPLE, len(completed)))
    done = done_ids(OUT)
    todo = [r for r in failed + sample if r["run_id"] not in done]
    print(f"{len(todo)} to judge ({len(failed)} failed runs, {len(sample)} completed sample)", flush=True)
    guard = SpendGuard(BEDROCK_CAP_USD)
    client = BedrockClient()

    def one(r):  # noqa: ANN001
        if not guard.ok():
            return
        verdict, usage = judge(client, r)
        guard.add(usage.cost_usd)
        append_jsonl(
            OUT,
            {
                "run_id": r["run_id"],
                "utility": r["utility"],
                "verdict": verdict,
                "judge": JUDGE_MODEL,
                "judge_usage": usage.to_dict(),
                "sampled_completed": r["utility"],
            },
        )

    with ThreadPoolExecutor(6) as pool:
        list(pool.map(one, todo))
    print(f"done, spent ${guard.total():.2f}")


if __name__ == "__main__":
    main()
