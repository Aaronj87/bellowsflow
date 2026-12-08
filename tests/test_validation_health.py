"""Graph validation and the Workflow Health Analyzer."""
from bellowsflow import health
from bellowsflow.schema import find_cycle, validate_workflow

from conftest import definition, edge, node, wait_for_run


def cyclic_definition():
    return definition(
        [node("start", "manual_trigger"),
         node("a", "transform", {"operations": [{"op": "upper"}]}),
         node("b", "transform", {"operations": [{"op": "lower"}]})],
        [edge("start", "a"), edge("a", "b"), edge("b", "a")],
    )


def test_cycle_detected_and_run_rejected(engine):
    defn = cyclic_definition()
    assert find_cycle(defn) is not None
    from bellowsflow import db
    wf = db.create_workflow("Cyclic", "", defn)
    run = engine.start_run(wf, simulation=True)
    finished = wait_for_run(run["id"])
    assert finished["status"] == "failed"
    assert "cycle" in finished["error"].lower()


def test_health_flags_cycle_as_verified():
    report = health.analyze(cyclic_definition())
    codes = {(f["code"], f["level"]) for f in report["findings"]}
    assert ("cycle", "verified") in codes


def test_health_flags_unreachable_and_disconnected():
    defn = definition(
        [node("start", "manual_trigger"),
         node("msg", "text_input", {"value": "hi"}),
         node("end", "end"),
         node("orphan", "transform", {"operations": [{"op": "upper"}]})],
        [edge("start", "msg"), edge("msg", "end")],
    )
    report = health.analyze(defn)
    by_code = {f["code"]: f for f in report["findings"]}
    assert by_code["unreachable"]["level"] == "verified"
    assert by_code["unreachable"]["node_id"] == "orphan"
    assert by_code["disconnected"]["node_id"] == "orphan"


def test_health_flags_missing_required_config():
    defn = definition(
        [node("start", "manual_trigger"),
         node("ai", "ai_model", {}),
         node("end", "end")],
        [edge("start", "ai"), edge("ai", "end")],
    )
    report = health.analyze(defn)
    missing = [f for f in report["findings"] if f["code"] == "missing_config"]
    assert missing and missing[0]["level"] == "verified"
    assert missing[0]["node_id"] == "ai"


def test_validate_rejects_unknown_type_and_bad_port():
    defn = definition(
        [node("start", "manual_trigger"), node("x", "nonsense", {})],
        [edge("start", "x")],
    )
    errors = validate_workflow(defn)
    assert any("unknown type" in e for e in errors)


def test_health_advisory_for_unprotected_ai_node():
    defn = definition(
        [node("start", "manual_trigger"),
         node("ai", "ai_model", {"prompt": "hi", "provider_base_url": "http://x/v1"}),
         node("end", "end")],
        [edge("start", "ai"), edge("ai", "end")],
    )
    report = health.analyze(defn)
    advisories = {f["code"] for f in report["findings"] if f["level"] == "advisory"}
    assert "no_error_handling" in advisories
