# Creating a Node Type

A node type is three small pieces. This describes the interface exactly as
implemented in this codebase.

## 1. Register the type in `bellowsflow/schema.py`

Add an entry to `NODE_TYPES`:

```python
"word_count": {"label": "Word Count", "required": ["input"]},
```

- `label` is the display name.
- `required` lists config keys the Health Analyzer treats as required
  (a missing key is a VERIFIED problem).
- Output ports are defined in `OUTPUT_PORTS` in the same file. Most types
  use the default `["out"]`. Only add ports if your executor returns a
  `branch` in its meta (see below), the way `condition` does.

## 2. Write the executor in `bellowsflow/nodes.py`

An executor is a function `(node, ctx) -> (output, meta)`:

```python
def exec_word_count(node, ctx):
    cfg = node.get("config", {})
    raw = _resolve(ctx, cfg["input"]) if cfg.get("input") else ctx["primary_input"]
    text = _stringify(raw)
    count = len(text.split())
    return {"count": count, "text": text}, {"inputs": {"input": raw}}
```

Register it in the `EXECUTORS` dict at the bottom of the module.

### The `ctx` dict

| Key | Meaning |
|---|---|
| `ctx["outputs"]` | `{node_id: output}` for nodes already executed in this run |
| `ctx["inputs"]` | The run's input object |
| `ctx["simulation"]` | `True` in simulation mode. When True your executor must not touch the network or any external service; return a clearly labeled stub instead. |
| `ctx["allow_local_network"]` | The run's SSRF override flag (see `bellowsflow/security.py`) |
| `ctx["primary_input"]` | Output of the first executed predecessor node |
| `ctx["sleep"]` | Cancellable sleep function; use it instead of `time.sleep` for waits |

Resolve config templates with `_resolve(ctx, value)` (handles
`{{node.output.field}}` and `{{input.field}}` references, raising
`TemplateError` on bad references).

### The `meta` dict

All keys are optional:

| Key | Meaning |
|---|---|
| `inputs` | The resolved inputs snapshot shown in the debugger |
| `tokens_in`, `tokens_out` | Token usage (AI nodes) |
| `cost` | Measured cost for this execution, in dollars |
| `branch` | For branching nodes: the output port name taken (`"true"`/`"false"`) |
| `note` | A short note recorded with the execution |

### Errors and approvals

- Raise `NodeError("message")` for an expected failure. The engine records
  it and applies the node's `retries` and `on_error` policy.
- Raise `ApprovalRequired(message, payload, ttl_seconds)` to pause the run
  for a human decision (this is how `human_approval` works). The engine
  creates the approval record, waits, and either resumes your run with an
  approval output or fails the node on rejection or expiry.
- Never raise bare exceptions for expected failures, and never call
  `eval`/`exec` on config values. The transform node's fixed operation set
  is the model to follow.

## 3. Add the editor fields in `static/app.js`

Add an entry to `NODE_META` with the node's label, color, and config field
definitions (`text`, `textarea`, `number`, `select`, or `json`). The
palette, canvas rendering, and inspector form are generated from this.

## 4. Test it

Add tests under `tests/` that call the executor through `EXECUTORS` with a
hand-built `ctx` (see `tests/test_execution.py` for the pattern), plus an
end-to-end run test if the node affects routing. If the node can touch the
network, add a simulation test proving it sends nothing when
`ctx["simulation"]` is True (see `tests/test_simulation_ssrf.py`).
