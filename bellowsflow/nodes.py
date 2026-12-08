"""Node executors.

Every executor receives (node, ctx) and returns (output, meta).
meta keys: inputs (resolved config snapshot for the debugger), tokens_in,
tokens_out, cost, branch (condition only), note.

ctx provides:
  outputs           {node_id: output} for nodes already executed
  inputs            the run's input dict
  simulation        bool: never touch the network when True
  allow_local_network  bool: SSRF guard override for this run
  primary_input     output of the first executed predecessor node
  sleep(seconds)    cancellable sleep used by the delay node

There is deliberately NO code-evaluation node and the transform node only
supports the fixed operation set below. Node configs can never run
arbitrary code.
"""
import hashlib
import json
import os
import time
import urllib.error
import urllib.request

from . import templating
from .security import SSRFError, check_url


class NodeError(Exception):
    """A node failed; the engine records it and applies on_error policy."""


class ApprovalRequired(Exception):
    """Raised by the human_approval node; the engine pauses the run."""

    def __init__(self, message, payload, ttl_seconds):
        super().__init__(message)
        self.message = message
        self.payload = payload
        self.ttl_seconds = ttl_seconds


def compute_cost(tokens_in, tokens_out, price_in_per_1m, price_out_per_1m):
    return (tokens_in / 1_000_000.0) * (price_in_per_1m or 0) + \
           (tokens_out / 1_000_000.0) * (price_out_per_1m or 0)


def _resolve(ctx, value):
    return templating.resolve(value, ctx["outputs"], ctx["inputs"])


def _stringify(value):
    if isinstance(value, str):
        return value
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, default=str)
    return str(value)


# ------------------------------------------------------------------ trigger

def exec_manual_trigger(node, ctx):
    return ctx["inputs"], {"inputs": {"run_inputs": ctx["inputs"]}}


def exec_text_input(node, ctx):
    cfg = node.get("config", {})
    value = _resolve(ctx, cfg.get("value", ""))
    return value, {"inputs": {"value": value}}


# ------------------------------------------------------------------ ai_model

def _simulated_ai_response(cfg, prompt):
    if cfg.get("simulated_response"):
        return cfg["simulated_response"]
    digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:8]
    return (
        "[SIMULATED AI RESPONSE] This is a deterministic demo response "
        f"(reference {digest}). No AI provider was called. The prompt was "
        f"{len(prompt)} characters long. Configure a provider and run in "
        "real mode for an actual model response."
    )


def exec_ai_model(node, ctx):
    cfg = node.get("config", {})
    prompt = _stringify(_resolve(ctx, cfg.get("prompt", "")))
    system = _stringify(_resolve(ctx, cfg.get("system_prompt", "")))
    model = cfg.get("model", "demo-model")
    price_in = float(cfg.get("price_input_per_1m", 0) or 0)
    price_out = float(cfg.get("price_output_per_1m", 0) or 0)
    snapshot = {"prompt": prompt, "system_prompt": system, "model": model}

    if ctx["simulation"]:
        text = _simulated_ai_response(cfg, prompt)
        text = _stringify(_resolve(ctx, text)) if "{{" in text else text
        tokens_in = int(cfg.get("est_input_tokens", 0) or 0) or max(1, len(prompt) // 4)
        tokens_out = int(cfg.get("est_output_tokens", 0) or 0) or max(1, len(text) // 4)
        return (
            {"text": text, "model": model, "simulated": True,
             "usage": {"prompt_tokens": tokens_in, "completion_tokens": tokens_out}},
            {"inputs": snapshot, "tokens_in": tokens_in, "tokens_out": tokens_out,
             "cost": compute_cost(tokens_in, tokens_out, price_in, price_out),
             "note": "SIMULATED response. No provider was called."},
        )

    base_url = (cfg.get("provider_base_url") or "").rstrip("/")
    if not base_url:
        raise NodeError(
            "AI model node has no provider_base_url configured. Configure an "
            "OpenAI-compatible endpoint, or run in simulation mode."
        )
    api_key = ""
    env_name = cfg.get("api_key_env")
    if env_name:
        api_key = os.environ.get(env_name, "")
        if not api_key:
            raise NodeError(
                f"Environment variable '{env_name}' named by api_key_env is "
                "not set, so no API key is available for this node."
            )
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    body = json.dumps({
        "model": model,
        "messages": messages,
        "temperature": float(cfg.get("temperature", 0.2)),
    }).encode("utf-8")
    req = urllib.request.Request(
        base_url + "/chat/completions", data=body, method="POST",
        headers={"Content-Type": "application/json",
                 **({"Authorization": f"Bearer {api_key}"} if api_key else {})},
    )
    timeout = float(cfg.get("timeout_seconds", 30) or 30)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise NodeError(f"AI provider returned HTTP {exc.code}.") from exc
    except Exception as exc:
        raise NodeError(f"AI provider request failed: {exc}") from exc
    try:
        text = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise NodeError("AI provider response did not contain choices[0].message.content.") from exc
    usage = data.get("usage") or {}
    tokens_in = int(usage.get("prompt_tokens") or max(1, len(prompt) // 4))
    tokens_out = int(usage.get("completion_tokens") or max(1, len(text) // 4))
    return (
        {"text": text, "model": data.get("model", model), "simulated": False,
         "usage": {"prompt_tokens": tokens_in, "completion_tokens": tokens_out}},
        {"inputs": snapshot, "tokens_in": tokens_in, "tokens_out": tokens_out,
         "cost": compute_cost(tokens_in, tokens_out, price_in, price_out)},
    )


# --------------------------------------------------------------- http_request

def exec_http_request(node, ctx):
    cfg = node.get("config", {})
    method = (cfg.get("method") or "GET").upper()
    url = _stringify(_resolve(ctx, cfg.get("url", "")))
    headers = _resolve(ctx, cfg.get("headers", {}) or {})
    body = cfg.get("body", "")
    body = _stringify(_resolve(ctx, body)) if body else ""
    snapshot = {"method": method, "url": url, "headers": headers, "body": body}

    if ctx["simulation"]:
        stub = cfg.get("simulated_body")
        if stub is None:
            stub = json.dumps({
                "simulated": True,
                "note": "SIMULATED HTTP response. No request was sent.",
                "echo": {"method": method, "url": url},
            })
        else:
            stub = _stringify(_resolve(ctx, stub))
        return (
            {"status": 200, "body": stub, "simulated": True, "url": url},
            {"inputs": snapshot,
             "note": "SIMULATED response. No HTTP request was sent."},
        )

    try:
        check_url(url, allow_local_network=ctx["allow_local_network"])
    except SSRFError as exc:
        raise NodeError(str(exc)) from exc
    timeout = float(cfg.get("timeout_seconds", 15) or 15)
    req = urllib.request.Request(
        url, method=method,
        data=body.encode("utf-8") if body else None,
        headers={str(k): str(v) for k, v in headers.items()},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            text = resp.read(200_000).decode("utf-8", errors="replace")
            status = resp.status
    except urllib.error.HTTPError as exc:
        text = exc.read(200_000).decode("utf-8", errors="replace")
        status = exc.code
        if status >= 500:
            raise NodeError(f"HTTP {status} from {url}") from exc
    except Exception as exc:
        raise NodeError(f"HTTP request failed: {exc}") from exc
    return ({"status": status, "body": text, "simulated": False, "url": url},
            {"inputs": snapshot})


# ---------------------------------------------------------------- json_parse

def exec_json_parse(node, ctx):
    cfg = node.get("config", {})
    raw = _resolve(ctx, cfg["input"]) if cfg.get("input") else ctx["primary_input"]
    if isinstance(raw, dict) and set(raw.keys()) == {"status", "body"} and "body" in raw:
        raw = raw["body"]
    if isinstance(raw, (dict, list)):
        return raw, {"inputs": {"input": raw}, "note": "Input was already structured."}
    if not isinstance(raw, str):
        raise NodeError(f"JSON Parse needs text input, got {type(raw).__name__}.")
    try:
        parsed = json.loads(raw)
    except ValueError as exc:
        raise NodeError(f"Invalid JSON: {exc}") from exc
    return parsed, {"inputs": {"input": raw}}


# ----------------------------------------------------------------- transform

def _dig(value, path):
    cur = value
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            raise NodeError(f"Transform pick: field '{part}' does not exist.")
    return cur


def exec_transform(node, ctx):
    cfg = node.get("config", {})
    if cfg.get("input"):
        value = _resolve(ctx, cfg["input"])
    else:
        value = ctx["primary_input"]
    operations = cfg.get("operations") or []
    if not isinstance(operations, list):
        raise NodeError("Transform operations must be a list.")
    for op in operations:
        if not isinstance(op, dict) or "op" not in op:
            raise NodeError(f"Invalid transform operation: {op!r}")
        kind = op["op"]
        if kind == "pick":
            value = _dig(value, op["path"])
        elif kind == "rename":
            if not isinstance(value, dict):
                raise NodeError("Transform rename needs an object input.")
            value = dict(value)
            if op["from"] in value:
                value[op["to"]] = value.pop(op["from"])
        elif kind == "template":
            tmpl = op.get("template", "")
            value = _stringify(_resolve(ctx, tmpl)).replace(
                "{value}", _stringify(value))
        elif kind == "concat":
            parts = [_stringify(_resolve(ctx, v)) for v in op.get("values", [])]
            value = op.get("separator", "").join(parts)
        elif kind == "upper":
            value = _stringify(value).upper()
        elif kind == "lower":
            value = _stringify(value).lower()
        elif kind == "trim":
            value = _stringify(value).strip()
        elif kind == "length":
            value = len(value) if isinstance(value, (str, list, dict)) else 0
        elif kind == "split":
            value = _stringify(value).split(op.get("separator", ","))
        elif kind == "join":
            if not isinstance(value, list):
                raise NodeError("Transform join needs a list input.")
            value = op.get("separator", "").join(_stringify(v) for v in value)
        elif kind == "default":
            if value is None or value == "":
                value = _resolve(ctx, op.get("value", ""))
        elif kind == "to_json":
            value = json.dumps(value, default=str)
        else:
            raise NodeError(f"Unknown transform operation '{kind}'.")
    return value, {"inputs": {"operations": operations}}


# ----------------------------------------------------------------- condition

def _coerce_pair(left, right):
    if isinstance(left, (int, float)) and isinstance(right, str):
        try:
            return left, float(right) if "." in right else int(right)
        except ValueError:
            return left, right
    if isinstance(right, (int, float)) and isinstance(left, str):
        try:
            return (float(left) if "." in left else int(left)), right
        except ValueError:
            return left, right
    return left, right


def exec_condition(node, ctx):
    cfg = node.get("config", {})
    left = _resolve(ctx, cfg.get("left"))
    operator = cfg.get("operator", "equals")
    right = _resolve(ctx, cfg.get("right")) if "right" in cfg else None
    left_c, right_c = _coerce_pair(left, right)
    if operator == "equals":
        result = left_c == right_c
    elif operator == "not_equals":
        result = left_c != right_c
    elif operator == "contains":
        result = _stringify(right) in _stringify(left)
    elif operator == "not_contains":
        result = _stringify(right) not in _stringify(left)
    elif operator == "greater_than":
        result = left_c > right_c
    elif operator == "less_than":
        result = left_c < right_c
    elif operator == "greater_or_equal":
        result = left_c >= right_c
    elif operator == "less_or_equal":
        result = left_c <= right_c
    elif operator == "empty":
        result = left is None or left == "" or left == [] or left == {}
    elif operator == "not_empty":
        result = not (left is None or left == "" or left == [] or left == {})
    elif operator == "is_true":
        result = left is True or _stringify(left).lower() == "true"
    else:
        raise NodeError(f"Unknown condition operator '{operator}'.")
    return (
        {"result": result, "left": left, "right": right},
        {"inputs": {"left": left, "operator": operator, "right": right},
         "branch": "true" if result else "false"},
    )


# ------------------------------------------------------------ human_approval

def exec_human_approval(node, ctx):
    cfg = node.get("config", {})
    message = _stringify(_resolve(ctx, cfg.get("message", "Approval required")))
    payload = _resolve(ctx, cfg["payload"]) if cfg.get("payload") else ctx["primary_input"]
    ttl = int(cfg.get("ttl_seconds", 3600) or 3600)
    raise ApprovalRequired(message, payload, ttl)


# --------------------------------------------------------------------- delay

def exec_delay(node, ctx):
    cfg = node.get("config", {})
    seconds = float(cfg.get("seconds", 1) or 0)
    if seconds > 60:
        raise NodeError("Delay is capped at 60 seconds.")
    if ctx["simulation"]:
        return (
            {"delayed_seconds": 0, "requested_seconds": seconds, "simulated": True},
            {"inputs": {"seconds": seconds},
             "note": "Delay skipped in simulation mode."},
        )
    ctx["sleep"](seconds)
    return ({"delayed_seconds": seconds, "requested_seconds": seconds,
             "simulated": False}, {"inputs": {"seconds": seconds}})


# -------------------------------------------------------------- format_output

def exec_format_output(node, ctx):
    cfg = node.get("config", {})
    fmt = cfg.get("format", "text")
    value = _resolve(ctx, cfg.get("template", ""))
    if fmt == "json":
        out = value
    elif fmt == "markdown":
        out = _stringify(value)
    else:
        out = _stringify(value)
    return out, {"inputs": {"format": fmt, "template": cfg.get("template", "")}}


def exec_end(node, ctx):
    cfg = node.get("config", {})
    if cfg.get("input"):
        value = _resolve(ctx, cfg["input"])
    else:
        value = ctx["primary_input"]
    return value, {"inputs": {"input": cfg.get("input")}}


EXECUTORS = {
    "manual_trigger": exec_manual_trigger,
    "text_input": exec_text_input,
    "ai_model": exec_ai_model,
    "http_request": exec_http_request,
    "json_parse": exec_json_parse,
    "transform": exec_transform,
    "condition": exec_condition,
    "human_approval": exec_human_approval,
    "delay": exec_delay,
    "format_output": exec_format_output,
    "end": exec_end,
}
