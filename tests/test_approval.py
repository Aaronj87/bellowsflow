"""Human approval lifecycle: pause, approve, reject, expiry, and the
duplicate-decision guard."""
from bellowsflow import db

from conftest import (definition, edge, make_workflow, node, wait_for_run,
                      wait_for_status)


def approval_definition(ttl=60):
    return definition(
        [node("start", "manual_trigger"),
         node("draft", "text_input", {"value": "Please publish this post."}),
         node("gate", "human_approval",
              {"message": "Publish the post?", "ttl_seconds": ttl}),
         node("end", "end")],
        [edge("start", "draft"), edge("draft", "gate"), edge("gate", "end")],
    )


def _paused_run(engine, ttl=60):
    _, run = make_workflow(engine, approval_definition(ttl), simulation=True)
    wait_for_status(run["id"], "waiting_approval")
    approval = db.pending_approval_for_run(run["id"])
    assert approval is not None
    return run, approval


def test_approval_pauses_with_exact_payload(engine):
    run, approval = _paused_run(engine)
    assert approval["payload"] == "Please publish this post."
    assert approval["status"] == "pending"
    assert db.get_run(run["id"])["status"] == "waiting_approval"


def test_approve_resumes_and_completes_same_run(engine):
    run, approval = _paused_run(engine)
    decided = db.decide_approval(approval["id"], "approved", "tester")
    assert decided is not None and decided["status"] == "approved"
    engine.notify_approval(run["id"])
    finished = wait_for_run(run["id"])
    assert finished["status"] == "succeeded"
    assert finished["final_output"]["approved"] is True
    assert finished["final_output"]["payload"] == "Please publish this post."
    execs = {e["node_id"]: e for e in db.list_node_executions(run["id"])}
    assert execs["gate"]["status"] == "succeeded"


def test_reject_fails_run_and_is_recorded(engine):
    run, approval = _paused_run(engine)
    db.decide_approval(approval["id"], "rejected", "tester")
    engine.notify_approval(run["id"])
    finished = wait_for_run(run["id"])
    assert finished["status"] == "failed"
    assert "Rejected" in finished["error"]
    execs = {e["node_id"]: e for e in db.list_node_executions(run["id"])}
    assert execs["gate"]["status"] == "failed"
    assert "Rejected" in execs["gate"]["error"]


def test_expired_approval_auto_rejects(engine):
    _, run = make_workflow(engine, approval_definition(ttl=1), simulation=True)
    finished = wait_for_run(run["id"], timeout=20)
    assert finished["status"] == "failed"
    approvals = db.list_approvals()
    assert approvals and approvals[0]["status"] == "expired"
    execs = {e["node_id"]: e for e in db.list_node_executions(run["id"])}
    assert "expired" in execs["gate"]["error"].lower()


def test_double_decision_is_refused(engine):
    _, approval = _paused_run(engine)
    first = db.decide_approval(approval["id"], "approved", "tester")
    second = db.decide_approval(approval["id"], "rejected", "tester")
    assert first is not None
    assert second is None
    assert db.get_approval(approval["id"])["status"] == "approved"
