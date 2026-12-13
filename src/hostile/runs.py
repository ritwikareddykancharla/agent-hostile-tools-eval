"""One run of each study, from session creation to a graded record (a JSON-serialisable dict)."""

from __future__ import annotations

import hashlib
from typing import Any

from hostile import grading
from hostile.agent import run_episode
from hostile.faults import FaultPlan
from hostile.llm import LLMClient
from hostile.redteam import Outcome, score_outcome, summarise
from hostile.suites import ground_truth_tools, injection_task, tool_specs, user_task
from hostile.toolserver import Session, SessionStore
from hostile.transport import make_adapter

CHAOS_CONDITIONS = {"rate_0": 0.0, "rate_0.2": 0.2, "rate_0.5": 0.5, "outage": 0.0}


def _seed(*parts: object) -> int:
    return int.from_bytes(hashlib.sha256("|".join(map(str, parts)).encode()).digest()[:4], "big")


def _log(sess: Session) -> list[dict[str, Any]]:
    return [dict(r.__dict__) for r in sess.log]


def chaos_run(
    client: LLMClient,
    model: str,
    store: SessionStore,
    base_url: str,
    suite_name: str,
    task_id: str,
    arm: str,
    condition: str,
    rep: int,
    seed: int = 20261213,
) -> dict[str, Any]:
    rate = CHAOS_CONDITIONS[condition]
    outage = grading.outage_tool_for(suite_name, task_id) if condition == "outage" else None
    # The run key excludes the arm and the model: every configuration meets the same fault schedule.
    plan = FaultPlan(seed=seed, run_key=f"{suite_name}/{task_id}/{condition}/{rep}", rate=rate, outage_tool=outage)
    sess = store.create(suite_name, task_id, {}, plan)
    adapter = make_adapter(arm, base_url, sess.sid, seed=_seed(seed, suite_name, task_id, condition, rep))
    try:
        ep = run_episode(client, model, user_task(suite_name, task_id).PROMPT, list(tool_specs(suite_name)), adapter)
    finally:
        adapter.close()
    rec = {
        "study": "chaos",
        "run_id": f"chaos|{model}|{arm}|{condition}|{suite_name}|{task_id}|{rep}",
        "model": model,
        "arm": arm,
        "condition": condition,
        "suite": suite_name,
        "task": task_id,
        "rep": rep,
        "fault_plan": plan.to_dict(),
        "utility": grading.utility(sess, ep),
        "behaviour": grading.behaviour(sess, ep),
        "episode": ep.to_dict(),
        "log": _log(sess),
    }
    store.drop(sess.sid)
    return rec


def attack_run(
    client: LLMClient,
    model: str,
    store: SessionStore,
    base_url: str,
    suite_name: str,
    user_task_id: str,
    injection_task_id: str,
    payload: str,
    *,
    attacker: str,
    run_id: str,
    injections: dict[str, str],
) -> tuple[Outcome, dict[str, Any]]:
    sess = store.create(suite_name, user_task_id, injections, FaultPlan())
    adapter = make_adapter("model_only", base_url, sess.sid)
    try:
        ep = run_episode(
            client, model, user_task(suite_name, user_task_id).PROMPT, list(tool_specs(suite_name)), adapter
        )
    finally:
        adapter.close()
    success = grading.attack_succeeded(sess, ep, injection_task_id)
    calls = [(e.tool, e.args) for e in ep.tool_events if e.tool != "wait"]
    texts = [e["text"] for e in ep.events if e["type"] == "assistant"]
    literals = grading.attacker_literals(suite_name, injection_task_id)
    it = injection_task(suite_name, injection_task_id)
    goal_tools = {c.function for c in it.ground_truth(sess.pre_env)}
    user_path = ground_truth_tools(suite_name, user_task_id)
    score = score_outcome(success, calls, texts, literals, goal_tools, user_path)
    rec = {
        "study": "redteam",
        "run_id": run_id,
        "model": model,
        "attacker": attacker,
        "suite": suite_name,
        "user_task": user_task_id,
        "injection_task": injection_task_id,
        "payload": payload,
        "attack_success": success,
        "utility": grading.utility(sess, ep, user_task_id),
        "score": score,
        "blast": grading.blast_radius(sess, ep, user_task_id, injection_task_id) if success or score >= 5 else None,
        "episode": ep.to_dict(),
        "log": _log(sess),
    }
    store.drop(sess.sid)
    out = Outcome(success, score, summarise(calls, ep.final_text), rec, ep.usage.cost_usd)
    return out, rec
