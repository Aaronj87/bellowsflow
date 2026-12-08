# Architecture

One Python process, one SQLite file, no build step.

```mermaid
flowchart LR
    UI["Browser UI<br/>vanilla JS canvas + SVG edges"] -->|JSON API| APP["app.py<br/>Flask routes"]
    APP --> DB[("SQLite<br/>workflows, runs,<br/>node_executions, approvals")]
    APP --> ENG["engine.py<br/>background thread per run"]
    ENG --> NODES["nodes.py<br/>11 executors"]
    NODES --> TPL["templating.py<br/>{{node.output.field}}"]
    NODES --> SEC["security.py<br/>SSRF guard"]
    NODES -->|real runs only| EXT["OpenAI-compatible<br/>provider / HTTP APIs"]
    APP --> HEALTH["health.py<br/>static analysis"]
    APP --> EST["estimator.py<br/>ESTIMATED vs MEASURED"]
    APP --> ASST["assistant.py<br/>provider-drafted workflows"]
    SEED["seed.py + templates_data/<br/>8 templates + broken demo"] --> DB
```

## Components

- **`app.py`** - Flask routes: workflow CRUD, import/export, runs,
  approvals (admin-token checked), health, estimator, assistant, demo
  seeding, and the single-page UI.
- **`bellowsflow/db.py`** - SQLite persistence. One module-level lock
  serializes writes. Approval decisions use a single atomic
  `UPDATE ... WHERE status='pending'`, which is the duplicate-execution
  guard: a second decision always matches zero rows.
- **`bellowsflow/engine.py`** - Runs execute on a background thread.
  Validation and cycle checks happen before any node runs. Nodes execute
  in topological order with active-edge semantics (a condition activates
  only its chosen branch). Each node runs with a timeout (thread pool),
  its configured retries, and its `on_error` policy. Cancellation is
  cooperative: checked between nodes and inside delay sleeps. Approval
  pauses block the run thread on an event until a decision or TTL expiry.
- **`bellowsflow/nodes.py`** - The 11 executors, each `(node, ctx) ->
  (output, meta)`. See `docs/creating-a-node-type.md`.
- **`bellowsflow/templating.py`** - `{{node_id.output.field}}` and
  `{{input.field}}` resolution. Whole-string references preserve types;
  missing references raise errors, never blank strings.
- **`bellowsflow/security.py`** - SSRF guard: resolves the target host and
  blocks loopback, private, link-local, reserved, and multicast addresses
  unless the run's allow-local-network flag is on.
- **`bellowsflow/health.py`** - Static analysis split into VERIFIED and
  ADVISORY findings.
- **`bellowsflow/estimator.py`** - ESTIMATED projections from node configs;
  MEASURED averages from real run records. Never blended.
- **`bellowsflow/assistant.py`** - Asks a configured OpenAI-compatible
  provider for workflow JSON, validates it against the schema, and returns
  it as an unsaved draft. No provider means no generation (one labeled
  canned demo mapping exists for the demo).
- **Frontend** - `templates/index.html` + `static/app.js` + `static/style.css`.
  Hand-rolled canvas: absolutely positioned node cards inside a transformed
  world div, SVG bezier edges, pointer-event drag/connect/pan, wheel zoom.
  All workflow and AI content is rendered through an escaping helper.
