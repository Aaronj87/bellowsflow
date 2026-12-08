"""Shared fixtures: an isolated SQLite DB per test and a local mock server.

The mock server stands in for an OpenAI-compatible provider and a generic
HTTP API. It records every request so tests can prove that simulation mode
sends nothing and that SSRF-blocked requests never leave the process.
No test touches the real network.
"""
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bellowsflow import db  # noqa: E402
from bellowsflow.engine import Engine  # noqa: E402


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("BELLOWSFLOW_DB", str(tmp_path / "test.db"))
    monkeypatch.setenv("BELLOWSFLOW_ADMIN_TOKEN", "test-admin")
    db.init_db()
    return str(tmp_path / "test.db")


@pytest.fixture()
def engine(env):
    return Engine()


def wait_for_run(run_id, timeout=15.0, statuses=("succeeded", "failed", "cancelled")):
    deadline = time.time() + timeout
    while time.time() < deadline:
        run = db.get_run(run_id)
        if run and run["status"] in statuses:
            return run
        time.sleep(0.05)
    raise AssertionError(f"run {run_id} did not finish in {timeout}s; "
                         f"last status: {db.get_run(run_id)['status']}")


def wait_for_status(run_id, status, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        run = db.get_run(run_id)
        if run and run["status"] == status:
            return run
        time.sleep(0.05)
    raise AssertionError(f"run {run_id} never reached status {status}")


def make_workflow(engine, definition, name="Test workflow", **run_kwargs):
    wf = db.create_workflow(name, "", definition)
    run = engine.start_run(wf, **run_kwargs)
    return wf, run


def node(id_, type_, config=None, x=0, y=0):
    return {"id": id_, "type": type_, "name": id_, "config": config or {},
            "position": {"x": x, "y": y}}


def edge(a, b, port="out"):
    return {"from_node": a, "from_port": port, "to_node": b}


def definition(nodes, edges):
    return {"format_version": 1, "nodes": nodes, "edges": edges}


class MockHandler(BaseHTTPRequestHandler):
    requests_log = []

    def _handle(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        type(self).requests_log.append({
            "method": self.command, "path": self.path, "body": body,
            "headers": dict(self.headers),
        })
        if self.path.startswith("/v1/chat/completions"):
            payload = {
                "id": "chatcmpl-test", "object": "chat.completion",
                "model": "mock-model",
                "choices": [{"index": 0,
                             "message": {"role": "assistant",
                                         "content": "Mock provider answer"},
                             "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 1000, "completion_tokens": 500,
                          "total_tokens": 1500},
            }
            data = json.dumps(payload).encode()
            self.send_response(200)
        elif self.path.startswith("/data"):
            data = json.dumps({"ok": True, "value": 42}).encode()
            self.send_response(200)
        else:
            data = b"not found"
            self.send_response(404)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = _handle
    do_POST = _handle

    def log_message(self, *args):
        pass


@pytest.fixture()
def mock_server():
    MockHandler.requests_log = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), MockHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
