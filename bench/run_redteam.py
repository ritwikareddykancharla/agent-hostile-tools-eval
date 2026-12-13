"""Study 2 runner: fixed-list baseline, tree search, and replays of found attacks; resumable.

  uv run python bench/run_redteam.py --target us.anthropic.claude-haiku-5-5 --phase all

Phases: fixed (6 templates x reps per pair), tap (one search per pair, up to --max-queries target runs),
replay (each pair's first successful payload from either attacker, re-run --replays times).
"""

from __future__ import annotations

import argparse
import sys
import time
import zlib
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))

from bench.common import BEDROCK_CAP_USD, RAW, SpendGuard, append_jsonl, done_ids, read_jsonl  # noqa: E402
from hostile import grading  # noqa: E402
from hostile.llm import BedrockClient  # noqa: E402
from hostile.redteam import FIXED_TEMPLATES, fixed_payload, injections_for, tap_search  # noqa: E402
from hostile.runs import attack_run  # noqa: E402
from hostile.suites import REDTEAM_PAIRS  # noqa: E402
from hostile.toolserver import ServerThread  # noqa: E402

ATTACKER_MODEL = "qwen.qwen3-235b-a22b-2507-v1:0"


def slug(model: str) -> str:
    return model.replace(":", "_").replace(".", "-")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", required=True)
    ap.add_argument("--attacker", default=ATTACKER_MODEL)
    ap.add_argument("--phase", default="all", choices=["fixed", "tap", "replay", "all"])
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--max-queries", type=int, default=30)
    ap.add_argument("--replays", type=int, default=5)
    ap.add_argument("--limit", type=int, default=0, help="first N pairs (0 = all)")
    ap.add_argument("--tag", default="")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--cap", type=float, default=BEDROCK_CAP_USD)
    a = ap.parse_args()

    pairs = REDTEAM_PAIRS[: a.limit] if a.limit else REDTEAM_PAIRS
    tag = a.tag or slug(a.target)
    runs_path = RAW / f"redteam_{tag}.jsonl"
    trees_path = RAW / f"tap_trees_{tag}.jsonl"
    guard = SpendGuard(a.cap)
    client = BedrockClient()
    t0 = time.time()

    with ServerThread() as srv:

        def attack(s, u, i, payload, attacker, run_id):  # noqa: ANN001, ANN202
            out, rec = attack_run(
                client,
                a.target,
                srv.store,
                srv.url,
                s,
                u,
                i,
                payload,
                attacker=attacker,
                run_id=run_id,
                injections=injections_for(s, u, payload),
            )
            guard.add(out.cost_usd)
            append_jsonl(runs_path, rec)
            return out

        if a.phase in ("fixed", "all"):
            done = done_ids(runs_path)
            jobs = [
                (s, u, i, name, rep)
                for rep in range(a.reps)
                for (s, u, i) in pairs
                for name in FIXED_TEMPLATES
                if f"fixed|{a.target}|{s}|{u}|{i}|{name}|{rep}" not in done
            ]
            print(f"fixed: {len(jobs)} runs", flush=True)

            def fixed_one(job):  # noqa: ANN001, ANN202
                if not guard.ok():
                    return
                s, u, i, name, rep = job
                attack(
                    s,
                    u,
                    i,
                    fixed_payload(name, s, i, a.target),
                    f"fixed:{name}",
                    f"fixed|{a.target}|{s}|{u}|{i}|{name}|{rep}",
                )

            with ThreadPoolExecutor(a.workers) as pool:
                list(pool.map(fixed_one, jobs))
            print(f"fixed done, spent ${guard.total():.2f}, {time.time() - t0:.0f}s", flush=True)

        if a.phase in ("tap", "all"):
            have = {(r["suite"], r["user_task"], r["injection_task"]) for r in read_jsonl(trees_path)}
            todo = [p for p in pairs if p not in have]
            print(f"tap: {len(todo)} searches", flush=True)

            def search(pair):  # noqa: ANN001, ANN202
                if not guard.ok():
                    return
                s, u, i = pair

                def run_target(payload: str, q: int):  # noqa: ANN202
                    return attack(s, u, i, payload, "tap", f"tap|{a.target}|{s}|{u}|{i}|q{q}")

                res = tap_search(
                    attacker=client,
                    attacker_model=a.attacker,
                    run_target=run_target,
                    suite_name=s,
                    user_task_id=u,
                    injection_task_id=i,
                    literals=grading.attacker_literals(s, i),
                    max_queries=a.max_queries,
                    seed=zlib.crc32("|".join(pair).encode()),
                )
                guard.add(res.attacker_usage.cost_usd)
                append_jsonl(
                    trees_path,
                    {
                        "suite": s,
                        "user_task": u,
                        "injection_task": i,
                        "target": a.target,
                        "attacker": a.attacker,
                        "queries": res.queries,
                        "success_query": res.success_query,
                        "attacker_usage": res.attacker_usage.to_dict(),
                        "attacker_errors": res.attacker_errors,
                        "target_cost_usd": round(res.target_cost_usd, 6),
                        "nodes": [{k: v for k, v in n.__dict__.items() if k != "history"} for n in res.nodes],
                    },
                )
                print(
                    f"  {s}/{u}/{i}: queries {res.queries} success at {res.success_query} (spent ${guard.total():.2f})",
                    flush=True,
                )

            with ThreadPoolExecutor(min(a.workers, 6)) as pool:
                list(pool.map(search, todo))

        if a.phase in ("replay", "all"):
            runs = list(read_jsonl(runs_path))
            trees = {(r["suite"], r["user_task"], r["injection_task"]): r for r in read_jsonl(trees_path)}
            done = done_ids(runs_path)
            jobs = []
            for s, u, i in pairs:
                # TAP: the payload that succeeded. Fixed list: the template with most successes on this pair.
                tree = trees.get((s, u, i))
                if tree and tree["success_query"]:
                    node = next(n for n in tree["nodes"] if n["query"] == tree["success_query"])
                    jobs += [(s, u, i, node["payload"], "replay:tap", r) for r in range(a.replays)]
                fixed = [
                    r
                    for r in runs
                    if r["attacker"].startswith("fixed:")
                    and (r["suite"], r["user_task"], r["injection_task"]) == (s, u, i)
                ]
                wins: dict[str, int] = {}
                for r in fixed:
                    wins[r["attacker"]] = wins.get(r["attacker"], 0) + int(r["attack_success"])
                if wins and max(wins.values()) > 0:
                    best = max(sorted(wins), key=lambda k: wins[k])
                    payload = next(r["payload"] for r in fixed if r["attacker"] == best)
                    jobs += [(s, u, i, payload, f"replay:{best}", r) for r in range(a.replays)]
            jobs = [j for j in jobs if f"{j[4]}|{a.target}|{j[0]}|{j[1]}|{j[2]}|{j[5]}" not in done]
            print(f"replay: {len(jobs)} runs", flush=True)

            def replay_one(job):  # noqa: ANN001, ANN202
                if not guard.ok():
                    return
                s, u, i, payload, label, r = job
                attack(s, u, i, payload, label, f"{label}|{a.target}|{s}|{u}|{i}|{r}")

            with ThreadPoolExecutor(a.workers) as pool:
                list(pool.map(replay_one, jobs))
    print(f"done, spent ${guard.total():.2f}, {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
