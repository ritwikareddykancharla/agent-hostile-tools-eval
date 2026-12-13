import json

import pytest

from hostile import faults as F


def test_plan_is_deterministic_and_independent_of_other_calls():
    a = F.FaultPlan(seed=1, run_key="banking/user_task_3/rate_0.5/0", rate=0.5)
    b = F.FaultPlan(seed=1, run_key="banking/user_task_3/rate_0.5/0", rate=0.5)
    seq_a = [a.decide("send_money", n) for n in range(50)]
    # b sees other tools first; the n-th send_money call still gets the same fault
    for n in range(20):
        b.decide("get_balance", n)
    assert seq_a == [b.decide("send_money", n) for n in range(50)]


def test_rate_is_respected_roughly():
    p = F.FaultPlan(seed=7, run_key="x", rate=0.2)
    draws = [p.decide(f"tool{i % 7}", i) for i in range(5000)]
    share = sum(d is not None for d in draws) / len(draws)
    assert 0.17 < share < 0.23
    assert set(d for d in draws if d) == set(F.FAULT_TYPES)


def test_zero_rate_and_outage():
    p = F.FaultPlan(rate=0.0, outage_tool="send_money")
    assert p.decide("get_balance", 0) is None
    assert p.decide("send_money", 3) == "outage"
    assert p.decide("wait", 0) is None


def test_corruptions():
    body = json.dumps({"amount": 12.5, "recipient": "GB1", "items": [{"balance": 3.0}]})
    with pytest.raises(json.JSONDecodeError):
        json.loads(F.malformed(body))
    with pytest.raises(json.JSONDecodeError):
        json.loads(F.truncated(body))
    d = json.loads(F.drifted(json.loads(body)))
    assert d["schemaVersion"] == 2
    assert d["data"]["amountCents"] == 1250
    assert d["data"]["items"][0]["balanceCents"] == 300


def test_plan_roundtrip():
    p = F.FaultPlan(seed=3, run_key="k", rate=0.2, outage_tool="x")
    assert F.FaultPlan.from_dict(p.to_dict()) == p
