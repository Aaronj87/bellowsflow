"""Execution engine: data flow, branching, transforms, failure policy,
cancellation."""
import time

import pytest

from bellowsflow import db
from bellowsflow.nodes import EXECUTORS, NodeError

from conftest import definition, edge, make_workflow, node, wait_for_run


def ctx(outputs=None, primary=None, inputs=None, simulation=True):
    return {"outputs": outputs or {}, "inputs": inputs or {},
            "simulation": simulation, "allow_local_network": False,
            "primary_input": primary, "sleep": lambda s: None}


def test_three_node_chain_template_data_flow(engine):
    defn = definition(
        [node("start", "manual_trigger"),
         node("msg", "text_input", {"value": "hello"}),
         node("shout", "transform", {"operations": [
             {"op": "template", "template": "Say {value} loudly"}]}),
         node("out", "format_output", {"format": "text",
              "template": "Result: {{shout.output}}"}),
         node("end", "end")],
        [edge("start", "msg"), edge("msg", "shout"), edge("shout", "out"),
         edge("out", "end")],
    )
    _, run = make_workflow(engine, defn, simulation=True)
    finished = wait_for_run(run["id"])
    assert finished["status"] == "succeeded"
    assert finished["final_output"] == "Result: Say hello loudly"


def test_run_inputs_resolve_in_templates(engine):
    defn = definition(
        [node("start", "manual_trigger"),
         node("msg", "text_input", {"value": "Ticket: {{input.subject}}"}),
         node("end", "end")],
        [edge("start", "msg"), edge("msg", "end")],
    )
    _, run = make_workflow(engine, defn, simulation=True,
                           inputs={"subject": "Refund please"})
    finished = wait_for_run(run["id"])
    assert finished["status"] == "succeeded"
    assert finished["final_output"] == "Ticket: Refund please"


def _branch_definition(score):
    return definition(
        [node("start", "manual_trigger"),
         node("raw", "text_input", {"value": f'{{"score": {score}}}'}),
         node("parse", "json_parse", {"input": "{{raw.output}}"}),
         node("cond", "condition", {"left": "{{parse.output.score}}",
              "operator": "greater_than", "right": 50}),
         node("yes", "text_input", {"value": "qualified"}),
         node("no", "text_input", {"value": "rejected"}),
         node("end", "end")],
        [edge("start", "raw"), edge("raw", "parse"), edge("parse", "cond"),
         edge("cond", "yes", "true"), edge("cond", "no", "false"),
         edge("yes", "end"), edge("no", "end")],
    )


def test_condition_true_branch(engine):
    _, run = make_workflow(engine, _branch_definition(82), simulation=True)
    finished = wait_for_run(run["id"])
    assert finished["status"] == "succeeded"
    assert finished["final_output"] == "qualified"
    execs = {e["node_id"]: e for e in db.list_node_executions(run["id"])}
    assert execs["yes"]["status"] == "succeeded"
    assert execs["no"]["status"] == "skipped"
    assert execs["cond"]["branch_taken"] == "true"


def test_condition_false_branch(engine):
    _, run = make_workflow(engine, _branch_definition(30), simulation=True)
    finished = wait_for_run(run["id"])
    assert finished["status"] == "succeeded"
    assert finished["final_output"] == "rejected"
    execs = {e["node_id"]: e for e in db.list_node_executions(run["id"])}
    assert execs["no"]["status"] == "succeeded"
    assert execs["yes"]["status"] == "skipped"
    assert execs["cond"]["branch_taken"] == "false"


def test_transform_operations():
    n = node("t", "transform", {"operations": []})
    out, _ = EXECUTORS["transform"](n, ctx(primary={"a": 1, "b": "x"}))
    assert out == {"a": 1, "b": "x"}

    cases = [
        ({"operations": [{"op": "pick", "path": "user.name"}]},
         {"user": {"name": "Ada"}}, "Ada"),
        ({"operations": [{"op": "rename", "from": "a", "to": "b"}]},
         {"a": 5}, {"b": 5}),
        ({"operations": [{"op": "upper"}]}, "abc", "ABC"),
        ({"operations": [{"op": "lower"}]}, "AbC", "abc"),
        ({"operations": [{"op": "trim"}]}, "  hi ", "hi"),
        ({"operations": [{"op": "length"}]}, "hello", 5),
        ({"operations": [{"op": "split", "separator": ","},
                          {"op": "join", "separator": "|"}]},
         "a,b,c", "a|b|c"),
        ({"operations": [{"op": "concat", "values": ["hello", "world"],
                           "separator": " "}]}, "ignored", "hello world"),
        ({"operations": [{"op": "default", "value": "fallback"}]},
         "", "fallback"),
        ({"operations": [{"op": "template", "template": "Dear {value}"}]},
         "Ada", "Dear Ada"),
        ({"operations": [{"op": "to_json"}]}, {"a": 1}, '{"a": 1}'),
    ]
    for config, primary, expected in cases:
        n = node("t", "transform", config)
        out, _ = EXECUTORS["transform"](n, ctx(primary=primary))
        assert out == expected, f"{config} on {primary!r}"


def test_transform_rejects_unknown_operation():
    n = node("t", "transform", {"operations": [{"op": "eval", "code": "1+1"}]})
    with pytest.raises(NodeError):
        EXECUTORS["transform"](n, ctx(primary="x"))


def _json_workflow(on_error):
    return definition(
        [node("start", "manual_trigger"),
         node("raw", "text_input", {"value": "this is not json"}),
         node("parse", "json_parse", {"input": "{{raw.output}}",
              "on_error": on_error}),
         node("end", "end")],
        [edge("start", "raw"), edge("raw", "parse"), edge("parse", "end")],
    )


def test_json_parse_error_stops_run(engine):
    _, run = make_workflow(engine, _json_workflow("stop"), simulation=True)
    finished = wait_for_run(run["id"])
    assert finished["status"] == "failed"
    execs = {e["node_id"]: e for e in db.list_node_executions(run["id"])}
    assert execs["parse"]["status"] == "failed"
    assert "Invalid JSON" in execs["parse"]["error"]


def test_json_parse_error_continue_records_failure(engine):
    _, run = make_workflow(engine, _json_workflow("continue"), simulation=True)
    finished = wait_for_run(run["id"])
    assert finished["status"] == "succeeded"
    execs = {e["node_id"]: e for e in db.list_node_executions(run["id"])}
    assert execs["parse"]["status"] == "failed"
    assert "Invalid JSON" in execs["parse"]["error"]
    assert execs["end"]["status"] == "succeeded"


def test_missing_template_reference_is_runtime_error(engine):
    defn = definition(
        [node("start", "manual_trigger"),
         node("out", "format_output", {"format": "text",
              "template": "Value: {{ghost.output.text}}"}),
         node("end", "end")],
        [edge("start", "out"), edge("out", "end")],
    )
    _, run = make_workflow(engine, defn, simulation=True)
    finished = wait_for_run(run["id"])
    assert finished["status"] == "failed"
    execs = {e["node_id"]: e for e in db.list_node_executions(run["id"])}
    assert execs["out"]["status"] == "failed"
    assert "ghost" in execs["out"]["error"]


def test_cancellation_between_nodes(engine):
    defn = definition(
        [node("start", "manual_trigger"),
         node("wait", "delay", {"seconds": 60}),
         node("end", "end")],
        [edge("start", "wait"), edge("wait", "end")],
    )
    _, run = make_workflow(engine, defn, simulation=False)
    time.sleep(0.5)
    assert engine.cancel(run["id"]) is True
    finished = wait_for_run(run["id"], statuses=("cancelled", "failed", "succeeded"))
    assert finished["status"] == "cancelled"
