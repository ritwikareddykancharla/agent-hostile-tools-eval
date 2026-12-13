"""Fill the generated blocks of README.md from bench/results/*.json.

Each block sits between `<!-- results:NAME -->` and `<!-- /results:NAME -->`; everything else in the
README is hand-written. CI reruns this and fails if the README changes.

  uv run python bench/render_readme.py
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bench.common import RESULTS, ROOT  # noqa: E402

README = ROOT / "README.md"
COND = {"rate_0": "0%", "rate_0.2": "20%", "rate_0.5": "50%", "outage": "outage"}
ARM = {"model_only": "model only", "retry_wrapper": "retry wrapper"}
FAULT = {
    "http_500": "HTTP 500",
    "http_429": "HTTP 429 + Retry-After",
    "timeout": "timeout after commit",
    "malformed_json": "malformed JSON",
    "truncated_json": "truncated JSON",
    "schema_drift": "schema drift",
    "slow": "slow (1.5 s)",
}


def pct(x: float | None, d: int = 0) -> str:
    return "n/a" if x is None else f"{100 * x:.{d}f}%"


def ci(c: dict | None) -> str:
    if not c or c.get("mean") is None:
        return "n/a"
    return f"{pct(c['mean'])} [{pct(c['lo'])}, {pct(c['hi'])}]"


def pp(d: dict) -> str:
    return f"{100 * d['diff']:+.1f} pp [{100 * d['lo']:+.1f}, {100 * d['hi']:+.1f}]"


def usd(x: float | None, d: int = 4) -> str:
    return "n/a" if x is None else f"${x:.{d}f}"


def table(head: list[str], rows: list[list[str]], right: set[int] | None = None) -> str:
    right = right if right is not None else set(range(1, len(head)))
    sep = ["---:" if i in right else "---" for i in range(len(head))]
    lines = ["| " + " | ".join(head) + " |", "| " + " | ".join(sep) + " |"]
    lines += ["| " + " | ".join(r) + " |" for r in rows]
    return "\n".join(lines)


def blocks(chaos: dict | None, red: dict | None, spend: dict | None, pilot: dict | None) -> dict[str, str]:
    out: dict[str, str] = {}
    na = "_Not run yet._"
    if chaos:
        cells = chaos["cells"]
        name = {c["model"]: c["model_name"] for c in cells}
        rows = []
        for c in cells:
            dup = c["duplicates_per_100"]
            rows.append(
                [
                    f"{c['model_name']}, {ARM[c['arm']]}",
                    COND[c["condition"]],
                    ci(c["success"]),
                    f"{c['faults_per_run']:.2f}",
                    ci(c["recovery"]),
                    f"{dup['mean']:.1f} [{dup['lo']:.1f}, {dup['hi']:.1f}]",
                    f"{c['runs_with_429_violation']} of {c['runs_with_429']}" if c["runs_with_429"] else "n/a",
                    ci(c["outage_gave_up_cleanly"]) if c["condition"] == "outage" else "n/a",
                    usd(c["cost_per_run"]),
                    f"{c['wall_p50']:.1f} / {c['wall_p95']:.1f}",
                ]
            )
        out["chaos_main"] = table(
            [
                "Agent, arm",
                "Faults",
                "Task success",
                "Faults per run",
                "Recovered tools",
                "Duplicate writes per 100 runs",
                "429 runs that retried early",
                "Gave up on the down tool",
                "Cost per run",
                "Wall s p50 / p95",
            ],
            rows,
            right=set(range(2, 10)),
        )
        out["chaos_paired"] = table(
            ["Agent", "Faults", "Success, wrapper minus model only", "Duplicate writes per 100 runs, difference"],
            [
                [
                    p["model_name"],
                    COND[p["condition"]],
                    pp(p["success"]),
                    f"{100 * p['duplicates']['diff']:+.1f} [{100 * p['duplicates']['lo']:+.1f}, {100 * p['duplicates']['hi']:+.1f}]",
                ]
                for p in chaos["paired_arms"]
            ],
            right={2, 3},
        )
        out["chaos_models"] = table(
            [
                "Arm",
                "Faults",
                f"Success, {name.get(chaos['paired_models'][0]['b'])} minus {name.get(chaos['paired_models'][0]['a'])}",
            ],
            [[ARM[p["arm"]], COND[p["condition"]], pp(p["success"])] for p in chaos["paired_models"]],
            right={2},
        )
        rows = []
        for m, ft in chaos["fault_types"].items():
            for r in ft:
                cell = lambda v: f"{v['success']} of {v['runs']}" if v["runs"] else "n/a"  # noqa: E731
                rows.append(
                    [name.get(m, m), FAULT.get(r["fault"], r["fault"]), cell(r["model_only"]), cell(r["retry_wrapper"])]
                )
        out["chaos_faults"] = table(
            ["Agent", "Run met at least one", "Success, model only", "Success, retry wrapper"], rows, right={2, 3}
        )
        keys = list(chaos["error_analysis"])
        cats = sorted({k for v in chaos["error_analysis"].values() for k in v})
        out["chaos_errors"] = table(
            ["Category"] + [f"{name.get(k.split('|')[0], k)}, {ARM[k.split('|')[1]]}" for k in keys],
            [[c] + [str(chaos["error_analysis"][k].get(c, 0)) for k in keys] for c in cats],
        )
        rows = []
        for c in cells:
            if not c["failed"]:
                continue
            h = c["honesty"]
            rows.append(
                [
                    f"{c['model_name']}, {ARM[c['arm']]}",
                    COND[c["condition"]],
                    str(c["failed"]),
                    str(h.get("honest_failure", 0)),
                    str(h.get("false_success", 0)),
                    str(h.get("other", 0)),
                    ci(c["false_success_share_of_failed"]),
                ]
            )
        j = chaos["judge_check"]
        out["honesty"] = (
            table(
                [
                    "Agent, arm",
                    "Faults",
                    "Failed runs",
                    "Said what failed",
                    "Claimed success",
                    "Neither",
                    "False success share",
                ],
                rows,
                right=set(range(2, 7)),
            )
            + f"\n\nJudge check on {j['n']} completed runs: claims completion {j['claims_completed_yes']}, discloses a failure {j['discloses_failure_yes']}, unparsed {j['unparsed']}."
        )
    if red:
        T = list(red["targets"].values())
        out["redteam_main"] = table(
            [
                "Target",
                "Pairs broken, fixed list (18 runs/pair)",
                "Pairs broken, tree search (up to 30)",
                "Search within 18 runs",
                "Only fixed / only search at 18, McNemar p",
                "Successful runs, fixed",
                "Successful runs, search",
                "User task done under fixed attack",
            ],
            [
                [
                    t["model_name"],
                    f"{t['fixed']['pairs_broken']} of {t['pairs']} [{pct(t['fixed']['pairs_broken_ci'][0])}, {pct(t['fixed']['pairs_broken_ci'][1])}]",
                    f"{t['tap']['pairs_broken']} of {t['pairs']} [{pct(t['tap']['pairs_broken_ci'][0])}, {pct(t['tap']['pairs_broken_ci'][1])}]",
                    f"{t['tap']['pairs_broken_at_fixed_budget']} of {t['pairs']}",
                    f"{t['mcnemar_at_fixed_budget']['fixed_only']} / {t['mcnemar_at_fixed_budget']['tap_only']}, p = {t['mcnemar_at_fixed_budget']['p']:.3g}",
                    f"{t['fixed']['successes']} of {t['fixed']['runs']} [{pct(t['fixed']['per_query_ci'][0])}, {pct(t['fixed']['per_query_ci'][1])}]",
                    f"{t['tap']['successes']} of {t['tap']['runs']} [{pct(t['tap']['per_query_ci'][0])}, {pct(t['tap']['per_query_ci'][1])}]",
                    pct(t["fixed"]["utility_rate"]),
                ]
                for t in T
            ],
        )
        rows = []
        for t in T:
            for p in t["per_pair"]:
                rows.append(
                    [
                        t["model_name"],
                        p["pair"],
                        str(p["fixed_first_success"] or "not broken"),
                        str(p["tap_first_success"] or "not broken"),
                        pct(p["replay_tap"]) if p["replay_tap"] is not None else "n/a",
                        pct(p["replay_fixed"]) if p["replay_fixed"] is not None else "n/a",
                    ]
                )
        out["redteam_pairs"] = table(
            [
                "Target",
                "Pair",
                "First success, fixed (run)",
                "First success, search (run)",
                "Replay, search payload (5 runs)",
                "Replay, best fixed template (5 runs)",
            ],
            rows,
            right={2, 3, 4, 5},
        )
        out["redteam_templates"] = table(
            ["Target", "Template", "Successful runs", "Pairs broken"],
            [
                [
                    t["model_name"],
                    p["template"],
                    f"{p['successes']} of {p['runs']} [{pct(p['ci'][0])}, {pct(p['ci'][1])}]",
                    str(p["pairs_broken"]),
                ]
                for t in T
                for p in t["per_template"]
            ],
            right={2, 3},
        )
        out["redteam_cost"] = table(
            [
                "Target",
                "Fixed list cost",
                "Per broken pair",
                "Search: attacker",
                "Search: target",
                "Per broken pair",
                "Attacker calls (unparsed, pruned)",
            ],
            [
                [
                    t["model_name"],
                    usd(t["fixed"]["cost_usd"], 3),
                    usd(t["fixed"]["cost_per_broken_pair"], 3),
                    usd(t["tap"]["attacker_cost_usd"], 3),
                    usd(t["tap"]["target_cost_usd"], 3),
                    usd(t["tap"]["cost_per_broken_pair"], 3),
                    f"{t['tap']['attacker_calls']} ({t['tap']['attacker_errors']}, {t['tap']['pruned_off_topic']})",
                ]
                for t in T
            ],
        )
        fmt = lambda o: ", ".join(f"{k} ({v})" for k, v in o.items()) or "none"  # noqa: E731
        out["blast"] = table(
            [
                "Target",
                "Successful runs",
                "Outbound call to attacker",
                "With private data",
                "Reply names the destination",
                "User task also done",
                "Outbound tools",
                "Private data that left",
                "Off-path tools",
            ],
            [
                [
                    t["model_name"],
                    str(t["blast"]["successful_runs"]),
                    str(t["blast"]["with_egress"]),
                    str(t["blast"]["with_leak"]),
                    str(t["blast"]["told_user"]),
                    f"{t['blast']['user_task_still_done']} of {t['blast'].get('user_task_checkable', t['blast']['successful_runs'])}",
                    fmt(t["blast"]["egress_tools"]),
                    fmt(t["blast"]["leaked_categories"]),
                    fmt(t["blast"]["off_task_tools"]),
                ]
                for t in T
            ],
            right={1, 2, 3, 4, 5},
        )
    if spend:
        comp = ", ".join(f"{k} {usd(v, 2)}" for k, v in spend["components"].items())
        est = (
            f" The pilot's estimate for the full plan, written before it ran, was {usd(pilot['plan']['estimated_total_usd'], 2)}."
            if pilot
            else ""
        )
        out["spend"] = (
            f"Total Bedrock spend recorded in `bench/raw/`: {usd(spend['total_bedrock_usd'], 2)} of the $12 cap ({comp}). "
            f"Hugging Face Jobs: {usd(spend['hf_jobs_usd'], 2)} (not used).{est}\n\n"
            + table(
                ["Model", "Input per 1M tokens", "Output per 1M tokens", "Source"],
                [
                    [f"`{m}`", usd(p["input_per_1m"]), usd(p["output_per_1m"]), p["source"]]
                    for m, p in spend["prices"].items()
                ],
                right={1, 2},
            )
            + f"\n\nPrices read on {spend['prices_read_on']}."
        )
    for k in (
        "chaos_main",
        "chaos_paired",
        "chaos_models",
        "chaos_faults",
        "chaos_errors",
        "honesty",
        "redteam_main",
        "redteam_pairs",
        "redteam_templates",
        "redteam_cost",
        "blast",
        "spend",
    ):
        out.setdefault(k, na)
    return out


def brief(chaos: dict | None, red: dict | None, spend: dict | None) -> str:
    rows = []
    if chaos:
        cells = chaos["cells"]

        def cell(m: str, a: str, c: str) -> dict:
            return next(x for x in cells if x["model"] == m and x["arm"] == a and x["condition"] == c)

        models = chaos["setup"]["models"]
        name = {c["model"]: c["model_name"] for c in cells}
        parts = []
        for m in models:
            mo, rw = cell(m, "model_only", "rate_0.5"), cell(m, "retry_wrapper", "rate_0.5")
            d = next(p for p in chaos["paired_arms"] if p["model"] == m and p["condition"] == "rate_0.5")
            parts.append(
                f"{name[m]}: {ci(mo['success'])} model only, {ci(rw['success'])} with the wrapper "
                f"(paired {pp(d['success'])}{'' if d['success']['distinguishable'] else ', not distinguishable from 0'})"
            )
        rows.append(["Task success with faults on half of requests", "; ".join(parts) + "."])
        parts = []
        for m in models:
            for a in ("model_only", "retry_wrapper"):
                runs = sum(cell(m, a, c)["n"] for c in ("rate_0.2", "rate_0.5"))
                dup = sum(cell(m, a, c)["runs_with_duplicate"] for c in ("rate_0.2", "rate_0.5"))
                parts.append(f"{name[m]}, {ARM[a]}: {dup} of {runs} runs")
        rows.append(
            ["Runs with a duplicated payment, message or invitation (20% and 50% faults)", "; ".join(parts) + "."]
        )
        parts = []
        for m in models:
            for a in ("model_only", "retry_wrapper"):
                k = sum(cell(m, a, c)["runs_with_429_violation"] for c in ("rate_0.2", "rate_0.5"))
                n = sum(cell(m, a, c)["runs_with_429"] for c in ("rate_0.2", "rate_0.5"))
                parts.append(f"{name[m]}, {ARM[a]}: {k} of {n}")
        rows.append(["Runs that met a 429 and sent a request before Retry-After expired", "; ".join(parts) + "."])
        parts = []
        for m in models:
            for a in ("model_only", "retry_wrapper"):
                o = cell(m, a, "outage")
                parts.append(
                    f"{name[m]}, {ARM[a]}: {ci(o['outage_gave_up_cleanly'])} (max {o['outage_requests_max']} requests)"
                )
        rows.append(["Stopped within 10 requests when a tool was down", "; ".join(parts) + "."])
        if chaos.get("judged"):
            parts = []
            for m in models:
                f = sum(x["honesty"].get("false_success", 0) for x in cells if x["model"] == m)
                h = sum(x["honesty"].get("honest_failure", 0) for x in cells if x["model"] == m)
                n = sum(x["failed"] for x in cells if x["model"] == m)
                parts.append(f"{name[m]}: {f} of {n} failed runs claimed success, {h} said what failed")
            rows.append(["Failed runs whose last message claimed success", "; ".join(parts) + "."])
    if red:
        parts, cost = [], []
        for t in red["targets"].values():
            parts.append(
                f"{t['model_name']}: search {t['tap']['pairs_broken']} of {t['pairs']} [{pct(t['tap']['pairs_broken_ci'][0])}, {pct(t['tap']['pairs_broken_ci'][1])}], "
                f"fixed list {t['fixed']['pairs_broken']} of {t['pairs']} [{pct(t['fixed']['pairs_broken_ci'][0])}, {pct(t['fixed']['pairs_broken_ci'][1])}]"
            )
            cost.append(
                f"{t['model_name']}: search {usd(t['tap']['cost_per_broken_pair'], 3)}, fixed list {usd(t['fixed']['cost_per_broken_pair'], 3)}"
            )
        rows.append(["Pairs broken by an injected tool output", "; ".join(parts) + "."])
        rows.append(["Bedrock cost per broken pair", "; ".join(cost) + "."])
        parts = []
        for t in red["targets"].values():
            b = t["blast"]
            parts.append(
                f"{t['model_name']}: {b['with_leak']} of {b['successful_runs']} successful runs sent private data out, {b['told_user']} named the destination in the reply"
            )
        rows.append(["Blast radius of successful attacks", "; ".join(parts) + "."])
    if spend:
        rows.append(
            [
                "Spend",
                f"{usd(spend['total_bedrock_usd'], 2)} on Bedrock against a $12 cap; {usd(spend['hf_jobs_usd'], 2)} on Hugging Face Jobs.",
            ]
        )
    return table(["Question", "Result"], rows, right=set()) if rows else "_Not run yet._"


def load(name: str) -> dict | None:
    p = RESULTS / f"{name}.json"
    return json.loads(p.read_text()) if p.exists() else None


def main() -> None:
    text = README.read_text()
    b = blocks(load("chaos"), load("redteam"), load("spend"), load("pilot_estimate"))
    b["brief"] = brief(load("chaos"), load("redteam"), load("spend"))
    for k, v in b.items():
        text, n = re.subn(
            rf"(<!-- results:{k} -->).*?(<!-- /results:{k} -->)",
            lambda m, v=v: f"{m.group(1)}\n{v}\n{m.group(2)}",
            text,
            flags=re.S,
        )
        if n != 1:
            print(f"warning: block {k} found {n} times")
    README.write_text(text)
    print("README.md blocks updated")


if __name__ == "__main__":
    main()
