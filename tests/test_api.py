"""API-level tests: CRUD, import/export, the approval guard rails, and
the guarantee that API keys never land in the database or exports."""
import json
import os
import time

import pytest

import app as app_module

from conftest import MockHandler, definition, edge, node

ADMIN = {"X-Admin-Token": "test-admin"}


@pytest.fixture()
def client(env):
    app_module.app.config["TESTING"] = True
    with app_module.app.test_client() as c:
        yield c


def simple_definition():
    return definition(
        [node("start", "manual_trigger"),
         node("msg", "text_input", {"value": "hello"}),
         node("end", "end")],
        [edge("start", "msg"), edge("msg", "end")],
    )


def poll_run(client, run_id, timeout=15):
    deadline = time.time() + timeout
    while time.time() < deadline:
        run = client.get(f"/api/runs/{run_id}").get_json()
        if run["status"] in ("succeeded", "failed", "cancelled",
                             "waiting_approval"):
            return run
        time.sleep(0.1)
    raise AssertionError("run did not settle in time")


def test_workflow_crud_and_duplicate(client):
    created = client.post("/api/workflows", json={
        "name": "CRUD", "description": "", "definition": simple_definition()})
    assert created.status_code == 201
    wid = created.get_json()["id"]

    assert client.get(f"/api/workflows/{wid}").get_json()["name"] == "CRUD"

    updated = client.put(f"/api/workflows/{wid}", json={
        "name": "CRUD v2", "description": "", "definition": simple_definition()})
    assert updated.get_json()["name"] == "CRUD v2"

    dup = client.post(f"/api/workflows/{wid}/duplicate")
    assert dup.status_code == 201
    assert dup.get_json()["name"] == "CRUD v2 (copy)"

    assert client.delete(f"/api/workflows/{wid}").status_code == 200
    assert client.get(f"/api/workflows/{wid}").status_code == 404


def test_create_rejects_invalid_definition(client):
    resp = client.post("/api/workflows", json={
        "name": "Bad", "definition": {"format_version": 99, "nodes": []}})
    assert resp.status_code == 400
    assert "error" in resp.get_json()


def test_import_export_round_trip(client):
    defn = simple_definition()
    created = client.post("/api/workflows", json={
        "name": "RoundTrip", "description": "d", "definition": defn})
    wid = created.get_json()["id"]
    exported = client.get(f"/api/workflows/{wid}/export").get_json()
    assert exported["definition"] == defn

    imported = client.post("/api/workflows/import", json=exported)
    assert imported.status_code == 201
    assert imported.get_json()["definition"] == defn


def test_import_rejects_malformed(client):
    resp = client.post("/api/workflows/import", json={
        "name": "Broken import",
        "definition": {"format_version": 1, "nodes": [
            {"id": "x", "type": "does_not_exist", "config": {}}],
            "edges": []}})
    assert resp.status_code == 400
    assert "unknown type" in resp.get_json()["error"]


def test_email_template_simulation_run_with_approval(client):
    client.post("/api/demo/seed")
    workflows = client.get("/api/workflows").get_json()
    email_wf = [w for w in workflows
                if w["name"] == "Email Drafting with Human Approval"][0]

    run = client.post(f"/api/workflows/{email_wf['id']}/runs",
                      json={"simulation": True}).get_json()
    run = poll_run(client, run["id"])
    assert run["status"] == "waiting_approval"
    assert run["simulation"] is True

    pending = client.get("/api/approvals?status=pending").get_json()
    mine = [a for a in pending if a["run_id"] == run["id"]]
    assert len(mine) == 1
    approval = mine[0]
    assert "Hi team" in json.dumps(approval["payload"])

    # No token and wrong token are both refused.
    assert client.post(f"/api/approvals/{approval['id']}/decide",
                       json={"decision": "approved"}).status_code == 401
    assert client.post(f"/api/approvals/{approval['id']}/decide",
                       json={"decision": "approved"},
                       headers={"X-Admin-Token": "wrong"}).status_code == 401

    ok = client.post(f"/api/approvals/{approval['id']}/decide",
                     json={"decision": "approved"}, headers=ADMIN)
    assert ok.status_code == 200

    deadline = time.time() + 15
    while time.time() < deadline:
        run = client.get(f"/api/runs/{run['id']}").get_json()
        if run["status"] in ("succeeded", "failed", "cancelled"):
            break
        time.sleep(0.1)
    assert run["status"] == "succeeded"
    assert run["simulation"] is True  # history keeps the SIMULATED label

    # The same approval cannot be decided twice, and a finished run
    # cannot be cancelled or resumed.
    again = client.post(f"/api/approvals/{approval['id']}/decide",
                        json={"decision": "rejected"}, headers=ADMIN)
    assert again.status_code == 409
    cancel = client.post(f"/api/runs/{run['id']}/cancel")
    assert cancel.status_code == 409


def test_api_key_never_stored(client, mock_server, monkeypatch, env):
    secret = "sk-test-secret-9f8e7d6c"
    monkeypatch.setenv("FF_TEST_KEY", secret)
    defn = definition(
        [node("start", "manual_trigger"),
         node("ai", "ai_model", {
             "prompt": "Hi", "provider_base_url": mock_server + "/v1",
             "model": "mock-model", "api_key_env": "FF_TEST_KEY"}),
         node("end", "end")],
        [edge("start", "ai"), edge("ai", "end")],
    )
    created = client.post("/api/workflows", json={
        "name": "KeyCheck", "description": "", "definition": defn})
    wid = created.get_json()["id"]
    run = client.post(f"/api/workflows/{wid}/runs",
                      json={"simulation": False}).get_json()
    run = poll_run(client, run["id"])
    assert run["status"] == "succeeded"

    # The key really was used against the mock provider...
    auth = MockHandler.requests_log[0]["headers"].get("Authorization")
    assert auth == f"Bearer {secret}"

    # ...but it appears nowhere it could leak: not in the DB file,
    # not in the workflow export, not in the run record.
    with open(os.environ["BELLOWSFLOW_DB"], "rb") as f:
        assert secret.encode() not in f.read()
    exported = client.get(f"/api/workflows/{wid}/export").get_data(as_text=True)
    assert secret not in exported
    run_json = client.get(f"/api/runs/{run['id']}").get_data(as_text=True)
    assert secret not in run_json
