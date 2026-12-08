"""Workflow Health Analyzer: static analysis of a workflow definition.

Findings are split into:
- "verified" problems: things that are provably wrong (a cycle, a template
  reference to a node that does not exist, a missing required config key).
- "advisory" items: risks worth a look (an AI node with no retries, an
  approval that can wait a day, an expensive AI node). Advisories are
  opinions, clearly labeled as such, never presented as errors.
"""
from . import templating
from .nodes import compute_cost
from .schema import (NODE_TYPES, find_cycle, node_map, reachable_from_triggers,
                     validate_workflow)

EXPENSIVE_RUN_THRESHOLD = 0.05  # USD per run


def analyze(definition):
    findings = []

    def verified(kind, message, node_id=None):
        findings.append({"level": "verified", "kind": kind, "code": kind,
                         "message": message, "node_id": node_id})

    def advisory(kind, message, node_id=None):
        findings.append({"level": "advisory", "kind": kind, "code": kind,
                         "message": message, "node_id": node_id})

    for err in validate_workflow(definition):
        verified("schema", err)

    nodes = node_map(definition)
    if not nodes:
        return {"findings": findings,
                "verified": [f for f in findings if f["level"] == "verified"],
                "advisory": [], "ok": False}

    cycle = find_cycle(definition)
    if cycle:
        verified("cycle", "Cycle detected: " + " -> ".join(cycle))

    reachable = reachable_from_triggers(definition)
    edges = definition.get("edges", [])
    connected = set()
    for e in edges:
        connected.add(e["from_node"])
        connected.add(e["to_node"])

    for nid, node in nodes.items():
        cfg = node.get("config", {}) or {}
        label = node.get("name", nid)
        # disconnected / unreachable
        if node["type"] != "manual_trigger" and nid not in reachable:
            verified("unreachable",
                     f"Node '{label}' ({nid}) cannot be reached from the trigger.",
                     nid)
        if len(nodes) > 1 and nid not in connected:
            verified("disconnected",
                     f"Node '{label}' ({nid}) has no connections at all.", nid)
        # missing required config
        for key in NODE_TYPES.get(node["type"], {}).get("required", []):
            if cfg.get(key) in (None, ""):
                verified("missing_config",
                         f"Node '{label}' ({nid}) is missing required config "
                         f"'{key}'.", nid)
        # template references to nonexistent nodes
        for ref in templating.find_references(cfg):
            if ref != "input" and ref not in nodes:
                verified("bad_reference",
                         f"Node '{label}' ({nid}) references "
                         f"'{ref}.output', but no node with id '{ref}' exists.",
                         nid)
        # advisories
        if node["type"] in ("ai_model", "http_request"):
            if not cfg.get("retries") and cfg.get("on_error", "stop") == "stop":
                advisory("no_error_handling",
                         f"Node '{label}' ({nid}) has no retries and stops the "
                         "run on failure. Consider retries or on_error=continue.",
                         nid)
        if node["type"] == "ai_model":
            est = compute_cost(int(cfg.get("est_input_tokens", 0) or 0),
                               int(cfg.get("est_output_tokens", 0) or 0),
                               float(cfg.get("price_input_per_1m", 0) or 0),
                               float(cfg.get("price_output_per_1m", 0) or 0))
            if est > EXPENSIVE_RUN_THRESHOLD:
                advisory("expensive",
                         f"AI node '{label}' ({nid}) is estimated at ${est:.3f} "
                         "per run from its configured token estimates and prices.",
                         nid)
            if not cfg.get("provider_base_url"):
                advisory("no_provider",
                         f"AI node '{label}' ({nid}) has no provider_base_url; "
                         "it can only run in simulation mode.", nid)
        if node["type"] == "human_approval":
            ttl = cfg.get("ttl_seconds")
            if ttl is None:
                advisory("approval_no_expiry",
                         f"Approval node '{label}' ({nid}) uses the default "
                         "1 hour expiry. Set ttl_seconds explicitly.", nid)
            elif int(ttl) > 24 * 3600:
                advisory("approval_long_expiry",
                         f"Approval node '{label}' ({nid}) can wait more than "
                         "24 hours for a decision.", nid)
        if node["type"] == "delay" and float(cfg.get("seconds", 0) or 0) > 30:
            advisory("long_delay",
                     f"Delay node '{label}' ({nid}) waits more than 30 seconds.",
                     nid)

    verified_list = [f for f in findings if f["level"] == "verified"]
    advisory_list = [f for f in findings if f["level"] == "advisory"]
    return {"findings": findings, "verified": verified_list,
            "advisory": advisory_list, "ok": len(verified_list) == 0}
