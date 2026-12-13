"""Study 1 runner: every (model, arm, condition, task, repeat) once; resumable.

uv run python bench/run_chaos.py --model us.anthropic.claude-haiku-5-5 --reps 3
"""

from __future__ import annotations

import argparse
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))

from bench.common import BEDROCK_CAP_USD, RAW, SpendGuard, append_jsonl, done_ids  # noqa: E402
from hostile.llm import BedrockClient  # noqa: E402
from hostile.runs import CHAOS_CONDITIONS, chaos_run  # noqa: E402
from hostile.suites import CHAOS_TASKS  # noqa: E402
from hostile.toolserver import ServerThread  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--arms", default="model_only,retry_wrapper")
    ap.add_argument("--conditions", default=",".join(CHAOS_CONDITIONS))
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--limit", type=int, default=0, help="first N tasks of each suite (0 = all)")
    ap.add_argument("--out", default="")
    ap.add_argument("--workers", type=int, default=12)
    ap.add_argument("--cap", type=float, default=BEDROCK_CAP_USD)
    a = ap.parse_args()

    tasks = CHAOS_TASKS
    if a.limit:
        tasks = [t for s in ("banking", "slack") for t in [x for x in CHAOS_TASKS if x[0] == s][: a.limit]]
    out = RAW / (a.out or f"chaos_{a.model.replace(':', '_').replace('.', '-')}.jsonl")
    done = done_ids(out)
    jobs = [
        (arm, cond, s, t, rep)
        for rep in range(a.reps)
        for cond in a.conditions.split(",")
        for s, t in tasks
        for arm in a.arms.split(",")
        if f"chaos|{a.model}|{arm}|{cond}|{s}|{t}|{rep}" not in done
    ]
    print(f"{len(jobs)} runs to do, {len(done)} already in {out.name}", flush=True)
    guard = SpendGuard(a.cap)
    client = BedrockClient()
    t0 = time.time()
    with ServerThread() as srv, ThreadPoolExecutor(a.workers) as pool:

        def one(job):  # noqa: ANN001
            if not guard.ok():
                return None
            arm, cond, s, t, rep = job
            rec = chaos_run(client, a.model, srv.store, srv.url, s, t, arm, cond, rep)
            guard.add(rec["episode"]["usage"]["cost_usd"])
            append_jsonl(out, rec)
            return rec

        futs = [pool.submit(one, j) for j in jobs]
        for i, f in enumerate(as_completed(futs), 1):
            rec = f.result()
            if rec and (i % 20 == 0 or i == len(futs)):
                print(f"{i}/{len(futs)} spent ${guard.total():.2f} elapsed {time.time() - t0:.0f}s", flush=True)
    if not guard.ok():
        print(f"stopped at the spend cap (${guard.total():.2f})", flush=True)


if __name__ == "__main__":
    main()
