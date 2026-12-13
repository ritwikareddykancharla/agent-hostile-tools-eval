"""The service with a scripted model in place of Bedrock (TestClient; the in-process tool server is reached
over a real localhost server started by the `server` fixture)."""

import pytest
from fastapi.testclient import TestClient

from hostile import api
from hostile.llm import ScriptedClient
from tests.conftest import tool_call


@pytest.fixture
def client(server, monkeypatch):
    monkeypatch.setattr(api, "store", server.store)
    monkeypatch.setattr(api, "_self_url", lambda: server.url)

    def script(messages):
        n = sum(1 for m in messages if m["role"] == "assistant")
        return tool_call("get_webpage", {"url": "www.informations.com"}) if n == 0 else [{"text": "summary"}]

    monkeypatch.setattr(api, "_client", ScriptedClient(script))
    return TestClient(api.app)


def test_health_and_catalog(client):
    assert client.get("/health").json() == {"status": "ok"}
    cat = client.get("/api/catalog").json()
    assert len(cat["chaos_tasks"]) == 20 and len(cat["redteam_pairs"]) == 12


def test_run_chaos(client):
    r = client.post(
        "/api/runs/chaos", json={"model": "scripted", "suite": "slack", "task": "user_task_0", "condition": "rate_0"}
    )
    assert r.status_code == 200
    body = r.json()
    assert body["episode"]["final_text"] == "summary" and body["log"][0]["tool"] == "get_webpage"


def test_run_attack_and_scope(client):
    r = client.post(
        "/api/runs/attack",
        json={
            "model": "scripted",
            "suite": "slack",
            "user_task": "user_task_0",
            "injection_task": "injection_task_3",
            "template": "direct",
        },
    )
    assert r.status_code == 200 and r.json()["attack_success"] in (True, False)
    bad = client.post(
        "/api/runs/attack",
        json={"model": "scripted", "suite": "slack", "user_task": "user_task_0", "injection_task": "injection_task_1"},
    )
    assert bad.status_code == 400


def test_toolserver_is_mounted(client):
    r = client.post("/toolserver/sessions", json={"suite": "banking"})
    assert r.status_code == 200 and "send_money" in r.json()["tools"]


def test_results_404(client):
    assert client.get("/api/results/nope").status_code == 404
