# Workflow JSON Format (format_version 1)

Workflows are plain JSON. The same document is used by the editor, the API,
import/export, and the template files in `templates_data/`.

```json
{
  "format_version": 1,
  "settings": { "timeout_seconds": 0 },
  "nodes": [
    { "id": "trigger", "type": "manual_trigger", "name": "Start",
      "config": {}, "position": { "x": 40, "y": 140 } },
    { "id": "msg", "type": "text_input", "name": "Message",
      "config": { "value": "Hello {{input.name}}" },
      "position": { "x": 300, "y": 140 } },
    { "id": "end", "type": "end", "name": "End",
      "config": {}, "position": { "x": 560, "y": 140 } }
  ],
  "edges": [
    { "from_node": "trigger", "from_port": "out", "to_node": "msg" },
    { "from_node": "msg", "from_port": "out", "to_node": "end" }
  ]
}
```

## Fields

- `format_version` (required): currently `1`. Imports with any other value
  are rejected with a clear error.
- `settings.timeout_seconds` (optional): whole-workflow timeout. `0` or
  absent means no limit. Per-node timeouts live in node config.
- `nodes[]`:
  - `id` (required, unique): referenced by edges and by templates.
  - `type` (required): one of the node types below.
  - `name`: display name.
  - `config`: per-type settings (see below). API keys are never stored
    here; AI nodes name an environment variable instead (`api_key_env`).
  - `position`: `{x, y}` canvas coordinates. Cosmetic; the engine ignores it.
- `edges[]`: `from_node`, `from_port`, `to_node`. Every node type has one
  output port named `out`, except `condition`, which has `true` and `false`.
  Cycles are rejected before a run starts.

## Data flow and template references

Execution follows edges in topological order. A node's *primary input* is
the output of its first executed predecessor. Node configs can also pull
values explicitly with template references inside any string:

- `{{node_id.output}}` - the whole output of an earlier node.
- `{{node_id.output.field}}` / `{{node_id.output.a.b}}` - a field inside it.
- `{{input.field}}` - a value from the run's input object.

A string that is exactly one reference keeps the referenced value's type
(number, object, list). References embedded in longer strings are
stringified (objects become compact JSON). A reference to a node that has
not produced output, or to a missing field, is a runtime error on that
node. It is never silently replaced with a blank string.

Branching: a `condition` node activates only the output port it selects.
Nodes downstream of the other port are recorded as `skipped`, and so is
anything reachable only through them.

## Node types and config

| Type | Purpose | Key config |
|---|---|---|
| `manual_trigger` | Starts the run. | (none) |
| `text_input` | A fixed or templated text value. | `value` |
| `ai_model` | One call to an OpenAI-compatible chat endpoint. | `provider_base_url`, `model`, `api_key_env`, `system_prompt`, `prompt`, `simulated_response`, `temperature`, `est_input_tokens`, `est_output_tokens`, `price_input_per_1m`, `price_output_per_1m`, `timeout_seconds`, `retries`, `on_error` |
| `http_request` | One HTTP request (SSRF-guarded). | `method`, `url`, `headers` (object), `body`, `simulated_body`, `timeout_seconds`, `retries`, `on_error` |
| `json_parse` | Parses text input as JSON. | `input` (blank = primary input), `on_error` |
| `transform` | A fixed, safe operation list. No code evaluation. | `input` (blank = primary input), `operations`, `on_error` |
| `condition` | Routes to the `true` or `false` port. | `left`, `operator`, `right` |
| `human_approval` | Pauses the run for a human decision. | `message`, `payload` (blank = primary input), `ttl_seconds` |
| `delay` | Waits (max 60s; skipped in simulation). | `seconds` |
| `format_output` | Renders a template as text, Markdown, or raw JSON value. | `format`, `template` |
| `end` | Collects the run's final output. | `input` (blank = primary input) |

Common per-node config: `retries` (extra attempts after a failure) and
`on_error`: `stop` (default; the run fails at this node) or `continue`
(the failure is recorded and the run carries on with a null output).

### Transform operations

`operations` is a list applied in order. Supported `op` values:
`pick` (`path`), `rename` (`from`, `to`), `template` (`template`, with
`{value}` as the current value), `concat` (`values`, `separator`),
`upper`, `lower`, `trim`, `length`, `split` (`separator`), `join`
(`separator`), `default` (`value`, used when the current value is null or
empty), `to_json`. Anything else is an error. There is no `eval`, no
expression language, and no way for a workflow to run arbitrary code.

### Condition operators

`equals`, `not_equals`, `contains`, `not_contains`, `greater_than`,
`less_than`, `greater_or_equal`, `less_or_equal`, `empty`, `not_empty`,
`is_true`. Numeric strings are coerced when the other side is a number.

## Run records

Every run stores its mode (simulation or real), inputs, status, final
output, total tokens, and total measured cost. Every node execution stores
its resolved inputs, outputs, status, error, duration, attempt count,
branch taken (condition nodes), tokens, and cost. Simulated runs are
flagged in the database and in every export.
