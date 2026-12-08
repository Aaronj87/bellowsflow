"""Cost estimator math (hand-checked) and measured/estimated separation,
plus the seeded broken demo workflow feeding the Health Analyzer."""
import pytest

from bellowsflow import db, estimator, health, seed

from conftest import definition, edge, node


def test_estimator_math_hand_checked():
    defn = definition(
        [node("start", "manual_trigger"),
         node("ai", "ai_model", {"prompt": "x", "est_input_tokens": 2000,
              "est_output_tokens": 1000, "price_input_per_1m": 2.50,
              "price_output_per_1m": 10.00}),
         node("end", "end")],
        [edge("start", "ai"), edge("ai", "end")],
    )
    est = estimator.estimate(defn, runs_per_day=100)
    # 2000/1M * $2.50 + 1000/1M * $10.00 = 0.005 + 0.010 = $0.015 per run
    assert est["label"] == "ESTIMATED"
    assert est["cost_per_run"] == pytest.approx(0.015)
    assert est["cost_per_day"] == pytest.approx(1.50)
    assert est["cost_per_month"] == pytest.approx(45.00)


def test_measured_is_null_without_real_runs(env):
    wf = db.create_workflow("No runs", "", definition(
        [node("start", "manual_trigger"), node("end", "end")],
        [edge("start", "end")]))
    measured = estimator.measured(wf["id"])
    assert measured["label"] == "MEASURED"
    assert measured["average_cost_per_run"] is None
    assert measured["runs_counted"] == 0


def test_seed_loads_templates_and_broken_demo(env):
    result = seed.seed_demo()
    assert len(result["templates_created"]) == 8
    assert result["workflows_created"] == [
        "Demo: Broken Referral Workflow (Intentional Errors)"]
    # Seeding is idempotent.
    again = seed.seed_demo()
    assert again["templates_created"] == [] and again["workflows_created"] == []


def test_health_finds_seeded_broken_reference(env):
    seed.seed_demo()
    broken = [w for w in db.list_workflows()
              if w["name"] == "Demo: Broken Referral Workflow "
              "(Intentional Errors)"][0]
    report = health.analyze(broken["definition"])
    refs = [f for f in report["findings"] if f["code"] == "bad_reference"]
    assert refs and refs[0]["level"] == "verified"
    assert refs[0]["node_id"] == "out"
    codes = {f["code"] for f in report["findings"]}
    assert "disconnected" in codes  # the orphan node
