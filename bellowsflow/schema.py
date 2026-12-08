"""Workflow format validation.

A workflow definition is versioned JSON:

    {
      "format_version": 1,
      "name": "Optional display name",
      "nodes": [{"id": "n1", "type": "text_input", "name": "Input",
                 "config": {...}, "position": {"x": 40, "y": 40}}],
      "edges": [{"from_node": "n1", "from_port": "out", "to_node": "n2"}]
    }

Every node type has exactly one input. Output ports: most types have a
single "out" port; "condition" has "true" and "false" ports.
"""
from . import FORMAT_VERSION

# Required config keys per node type (used by validation and health checks).
NODE_TYPES = {
    "manual_trigger": {"label": "Manual Trigger", "required": []},
    "text_input": {"label": "Text Input", "required": ["value"]},
    "ai_model": {"label": "AI Model", "required": ["prompt"]},
    "http_request": {"label": "HTTP Request", "required": ["url"]},
    "json_parse": {"label": "JSON Parse", "required": ["input"]},
    "transform": {"label": "Transform", "required": ["operations"]},
    "condition": {"label": "Condition", "required": ["left", "operator"]},
    "human_approval": {"label": "Human Approval", "required": ["message"]},
    "delay": {"label": "Delay", "required": ["seconds"]},
    "format_output": {"label": "Format Output", "required": ["template"]},
    "end": {"label": "End", "required": []},
}

OUTPUT_PORTS = {t: ["out"] for t in NODE_TYPES}
OUTPUT_PORTS["condition"] = ["true", "false"]
TRIGGER_TYPES = {"manual_trigger"}


def node_map(definition):
    return {n["id"]: n for n in definition.get("nodes", [])}


def edges_from(definition, node_id):
    return [e for e in definition.get("edges", []) if e["from_node"] == node_id]


def edges_to(definition, node_id):
    return [e for e in definition.get("edges", []) if e["to_node"] == node_id]


def validate_workflow(definition):
    """Return a list of structural error strings ([] means valid)."""
    errors = []
    if not isinstance(definition, dict):
        return ["Workflow definition must be a JSON object."]
    if definition.get("format_version") != FORMAT_VERSION:
        errors.append(
            f"format_version must be {FORMAT_VERSION}, got "
            f"{definition.get('format_version')!r}."
        )
    nodes = definition.get("nodes")
    if not isinstance(nodes, list) or not nodes:
        errors.append("Workflow must contain at least one node.")
        return errors
    ids = set()
    for node in nodes:
        if not isinstance(node, dict) or not node.get("id"):
            errors.append("Every node must have an id.")
            continue
        if node["id"] in ids:
            errors.append(f"Duplicate node id '{node['id']}'.")
        ids.add(node["id"])
        if node.get("type") not in NODE_TYPES:
            errors.append(
                f"Node '{node['id']}' has unknown type '{node.get('type')}'."
            )
        if not isinstance(node.get("config", {}), dict):
            errors.append(f"Node '{node['id']}' config must be an object.")
    edges = definition.get("edges", [])
    if not isinstance(edges, list):
        errors.append("edges must be a list.")
        return errors
    for edge in edges:
        if not isinstance(edge, dict):
            errors.append("Every edge must be an object.")
            continue
        src, dst = edge.get("from_node"), edge.get("to_node")
        if src not in ids:
            errors.append(f"Edge references unknown source node '{src}'.")
        if dst not in ids:
            errors.append(f"Edge references unknown target node '{dst}'.")
        if src in ids:
            port = edge.get("from_port", "out")
            valid = OUTPUT_PORTS.get(
                next(n["type"] for n in nodes if n["id"] == src), ["out"])
            if port not in valid:
                errors.append(
                    f"Edge from '{src}' uses port '{port}', but that node "
                    f"type only has ports {valid}."
                )
    if not any(n.get("type") in TRIGGER_TYPES for n in nodes if isinstance(n, dict)):
        errors.append("Workflow has no trigger node (manual_trigger).")
    return errors


def find_cycle(definition):
    """Return a list of node ids forming a cycle, or None."""
    graph = {}
    for node in definition.get("nodes", []):
        graph[node["id"]] = []
    for edge in definition.get("edges", []):
        if edge["from_node"] in graph and edge["to_node"] in graph:
            graph[edge["from_node"]].append(edge["to_node"])
    WHITE, GRAY, BLACK = 0, 1, 2
    color = {n: WHITE for n in graph}
    stack = []

    def visit(u):
        color[u] = GRAY
        stack.append(u)
        for v in graph[u]:
            if color[v] == GRAY:
                return stack[stack.index(v):] + [v]
            if color[v] == WHITE:
                found = visit(v)
                if found:
                    return found
        stack.pop()
        color[u] = BLACK
        return None

    for n in graph:
        if color[n] == WHITE:
            found = visit(n)
            if found:
                return found
    return None


def topo_order(definition):
    """Kahn's algorithm. Raises ValueError on a cycle."""
    nodes = node_map(definition)
    indegree = {nid: 0 for nid in nodes}
    outgoing = {nid: [] for nid in nodes}
    for edge in definition.get("edges", []):
        if edge["from_node"] in nodes and edge["to_node"] in nodes:
            outgoing[edge["from_node"]].append(edge["to_node"])
            indegree[edge["to_node"]] += 1
    queue = sorted(nid for nid, d in indegree.items() if d == 0)
    order = []
    while queue:
        u = queue.pop(0)
        order.append(u)
        for v in outgoing[u]:
            indegree[v] -= 1
            if indegree[v] == 0:
                queue.append(v)
    if len(order) != len(nodes):
        raise ValueError("Workflow graph contains a cycle.")
    return order


def reachable_from_triggers(definition):
    nodes = node_map(definition)
    seen = set()
    stack = [nid for nid, n in nodes.items() if n["type"] in TRIGGER_TYPES]
    outgoing = {}
    for edge in definition.get("edges", []):
        outgoing.setdefault(edge["from_node"], []).append(edge["to_node"])
    while stack:
        u = stack.pop()
        if u in seen:
            continue
        seen.add(u)
        stack.extend(outgoing.get(u, []))
    return seen
