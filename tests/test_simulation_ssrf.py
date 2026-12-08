"""Simulation isolation, real-mode AI against a local mock provider,
the SSRF guard, and simulation delay behavior."""
import time

import pytest

from bellowsflow import db

from conftest import (MockHandler, definition, edge, make_workflow, node,
                      wait_for_run)


def ai_http_definition(mock):
    return definition(
        [node("start", "manual_trigger"),
         node("ai", "ai_model", {
             "prompt": "Summarize the data",
             "provider_base_url": mock + "/v1", "model": "mock-model",
             "simulated_response": "SIM answer",
             "price_input_per_1m": 2.50, "price_output_per_1m": 10.00}),
         node("fetch", "http_request", {
             "method": "GET", "url": mock + "/data",
             "simulated_body": '{"tickets": 3}'}),
         node("end", "end")],
        [edge("start", "ai"), edge("ai", "fetch"), edge("fetch", "end")],
    )


def test_simulation_makes_zero_external_calls(engine, mock_server):
    _, run = make_workflow(engine, ai_http_definition(mock_server),
                           simulation=True)
    finished = wait_for_run(run["id"])
    assert finished["status"] == "succeeded"
    assert finished["simulation"] is True
    assert MockHandler.requests_log == []
    execs = {e["node_id"]: e for e in db.list_node_executions(run["id"])}
    assert execs["ai"]["outputs"]["simulated"] is True
    assert execs["ai"]["outputs"]["text"] == "SIM answer"
    assert execs["fetch"]["outputs"]["simulated"] is True
    assert execs["fetch"]["outputs"]["body"] == '{"tickets": 3}'


def test_real_ai_against_mock_provider_costs(engine, mock_server):
    defn = definition(
        [node("start", "manual_trigger"),
         node("ai", "ai_model", {
             "prompt": "Hello provider",
             "provider_base_url": mock_server + "/v1", "model": "mock-model",
             "price_input_per_1m": 2.50, "price_output_per_1m": 10.00}),
         node("end", "end")],
        [edge("start", "ai"), edge("ai", "end")],
    )
    _, run = make_workflow(engine, defn, simulation=False)
    finished = wait_for_run(run["id"])
    assert finished["status"] == "succeeded"
    assert len(MockHandler.requests_log) == 1
    assert MockHandler.requests_log[0]["path"] == "/v1/chat/completions"
    execs = {e["node_id"]: e for e in db.list_node_executions(run["id"])}
    ai = execs["ai"]
    assert ai["outputs"]["text"] == "Mock provider answer"
    assert ai["tokens_in"] == 1000 and ai["tokens_out"] == 500
    # Hand-checked: 1000/1M * $2.50 + 500/1M * $10.00 = 0.0025 + 0.005
    assert ai["cost"] == pytest.approx(0.0075)
    assert finished["total_cost"] == pytest.approx(0.0075)
    assert finished["total_tokens"] == 1500


def test_ssrf_blocks_loopback_without_flag(engine, mock_server):
    defn = definition(
        [node("start", "manual_trigger"),
         node("fetch", "http_request", {"method": "GET",
              "url": mock_server + "/data"}),
         node("end", "end")],
        [edge("start", "fetch"), edge("fetch", "end")],
    )
    _, run = make_workflow(engine, defn, simulation=False,
                           allow_local_network=False)
    finished = wait_for_run(run["id"])
    assert finished["status"] == "failed"
    execs = {e["node_id"]: e for e in db.list_node_executions(run["id"])}
    assert "Blocked" in execs["fetch"]["error"]
    assert MockHandler.requests_log == []


def test_ssrf_allows_local_with_flag(engine, mock_server):
    defn = definition(
        [node("start", "manual_trigger"),
         node("fetch", "http_request", {"method": "GET",
              "url": mock_server + "/data"}),
         node("end", "end")],
        [edge("start", "fetch"), edge("fetch", "end")],
    )
    _, run = make_workflow(engine, defn, simulation=False,
                           allow_local_network=True)
    finished = wait_for_run(run["id"])
    assert finished["status"] == "succeeded"
    assert len(MockHandler.requests_log) == 1
    execs = {e["node_id"]: e for e in db.list_node_executions(run["id"])}
    assert execs["fetch"]["outputs"]["status"] == 200
    assert '"value": 42' in execs["fetch"]["outputs"]["body"]


def test_simulation_delay_is_instant(engine):
    defn = definition(
        [node("start", "manual_trigger"),
         node("wait", "delay", {"seconds": 60}),
         node("end", "end")],
        [edge("start", "wait"), edge("wait", "end")],
    )
    t0 = time.time()
    _, run = make_workflow(engine, defn, simulation=True)
    finished = wait_for_run(run["id"])
    elapsed = time.time() - t0
    assert finished["status"] == "succeeded"
    assert elapsed < 10
    execs = {e["node_id"]: e for e in db.list_node_executions(run["id"])}
    assert execs["wait"]["outputs"]["simulated"] is True
    assert execs["wait"]["outputs"]["delayed_seconds"] == 0
