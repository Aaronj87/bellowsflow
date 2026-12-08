# BellowsFlow

A lightweight, local-first visual workflow automation platform for
AI-powered business processes. Drag nodes onto a canvas, wire them
together, and run business workflows that mix AI model calls, HTTP
requests, branching logic, and human approvals, with every run recorded
in detail.

> **Name note:** This project was built under the working name
> "FlowForge AI." A name check rated that name AVOID: FlowForge Inc.
> was the Node-RED company (now FlowFuse), and live products and
> packages also use it. On 2026-12-08 the project was renamed to
> **BellowsFlow**, the only fully clear name across two screening
> rounds. A bellows is the forge instrument that keeps air flowing
> through the fire; this app keeps work flowing through AI business
> processes.

## Why this exists

Full platforms like n8n, Node-RED, Langflow, Flowise, and Dify are
powerful, but they are a lot of machinery for a small team that wants to
automate a handful of AI-assisted processes on one machine. BellowsFlow is
the small end of that trade: one Python process, one SQLite file, no
build step, and a short list of node types that cover the common shape
of AI business workflows (draft with AI, route on a condition, ask a
human, format the result).

## Features

- **Visual editor.** Hand-rolled canvas (vanilla JS + SVG edges): drag
  nodes, connect ports, pan, zoom, per-type config panel with the fields
  each node actually uses. Light and dark themes.
- **11 real node types.** Manual trigger, text input, AI model
  (OpenAI-compatible endpoints), HTTP request, JSON parse, transform
  (a fixed safe operation set, no code evaluation), condition with
  true/false branches, human approval, delay, format output, end.
- **Human approval as a first-class step.** A run pauses at an approval
  node; the Approvals tab shows the exact payload; approve resumes the
  same run, reject fails it with the rejection recorded. Approvals expire
  after a configurable TTL and cannot be decided twice.
- **Simulation mode.** Runs that never call an AI provider and never send
  an HTTP request. AI and HTTP nodes return labeled stubs, delays are
  instant, and simulated runs are badged in the UI, the history, and
  exports.
- **Execution history and debugger.** Every node execution records its
  resolved inputs, outputs, duration, attempts, branch taken, tokens,
  and cost. The debugger view adds troubleshooting suggestions generated
  from that recorded evidence.
- **Workflow Health Analyzer.** Static checks before you run: cycles,
  unreachable or disconnected nodes, missing required config, and
  references to nonexistent nodes (VERIFIED), plus advisory items like
  AI nodes with no error handling or approval nodes with no expiry.
- **Cost estimator.** Per-run, per-day, and per-month projections from
  AI node pricing and expected token counts, labeled ESTIMATED, shown
  next to measured averages from real runs, labeled MEASURED. Never
  blended.
- **Workflow assistant.** With an OpenAI-compatible provider configured,
  describe a process in words and get a schema-validated workflow draft
  in the editor (never auto-saved, never auto-run). Without a provider,
  the feature explains itself and points at the template gallery; the
  demo includes one clearly labeled canned example.
- **8 templates** that run end to end in simulation with zero config:
  customer support classification, document information extraction,
  email drafting with human approval, business report summarization,
  API data collection and analysis, lead qualification, AI content
  review, and structured data validation. Plus one deliberately broken
  demo workflow so the Health Analyzer has something real to find.
- **Versioned JSON format.** Workflows import and export as documented
  JSON (`format_version: 1`); malformed imports are rejected with clear
  errors. See `docs/workflow-format.md`.

## What running it shows

There are no screenshots in this repository. When the app is running,
the browser shows a single-page interface with tabs for the workflow
editor, templates, approvals, run history, and the cost estimator. The
editor is a canvas where nodes can be dragged and connected, with a
configuration panel for the selected node. The Approvals tab lists any
run paused at a human approval node with the exact payload to review,
and the run history and debugger views show each recorded node
execution for a finished run.

## Quickstart

```bash
bash run.sh
```

That creates a local virtualenv, installs Flask (the only runtime
dependency), and serves the app at http://127.0.0.1:5860.

On Windows, run the PowerShell equivalent from the project folder:

```powershell
.\run.ps1
```

It does the same thing: creates a local virtualenv on first run,
installs Flask, and starts the app. WSL users can use `bash run.sh`
as above.

Then click **Seed demo data** on the Templates tab and run any template
in simulation mode. No accounts, no API keys, no network calls.

### Configuration

| Environment variable | Default | Meaning |
|---|---|---|
| `BELLOWSFLOW_PORT` | `5860` | Port to serve on (127.0.0.1 only) |
| `BELLOWSFLOW_DB` | `bellowsflow.db` in the project folder | SQLite database path |
| `BELLOWSFLOW_ADMIN_TOKEN` | local demo token | Required to approve or reject in the Approvals tab. When unset, the app uses the clearly documented local demo token `demo-admin-token` so the demo works out of the box. Set a real token for anything beyond a local demo. See `SECURITY.md`. |

AI provider keys are never stored in workflows or the database. An AI
node names an environment variable (`api_key_env`); the key is read from
the environment at run time only.

### Real runs

A real (non-simulation) run needs an AI node with a provider base URL
(for example a local model server or an OpenAI-compatible API) or HTTP
nodes pointing at reachable services. HTTP targets that resolve to
loopback or private addresses are blocked unless you tick **Allow local
network targets** for that run. See `SECURITY.md` for the full model.

## Architecture

One process, one SQLite file, no build step. Flask routes in `app.py`;
the engine, node executors, templating, SSRF guard, health analyzer,
estimator, and assistant each live in a small module under `bellowsflow/`.
The workflow JSON schema is documented in `docs/workflow-format.md`,
the architecture in `docs/architecture.md`, and the node developer
interface in `docs/creating-a-node-type.md`.

## Development

```bash
.venv/bin/pip install pytest
.venv/bin/python -m pytest tests/ -q
```

The suite (36 tests) covers graph validation, data flow, branching,
transforms, failure policy, cancellation, the full approval lifecycle,
simulation isolation (a recording mock server proves nothing is sent),
the SSRF guard, real-mode AI cost math against a local mock provider,
import/export round trips, the health analyzer, estimator math, and the
guarantee that API keys never reach the database or exports. Tests never
touch the real network.

## Roadmap (not implemented)

- Scheduled and webhook triggers (only manual triggers today)
- More node types (email send, file read/write, database query)
- Multi-user accounts and roles (the admin token is a local demo model)
- Run retries at the workflow level and parallel branch execution
  (execution is sequential today)

## License

MIT. See `LICENSE`.
