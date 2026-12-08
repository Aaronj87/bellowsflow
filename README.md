# BellowsFlow

A local-first visual workflow builder for AI-assisted business processes: drag nodes onto a canvas, wire them together, and run workflows that mix AI model calls, HTTP requests, branching logic, and human approvals, with every run recorded step by step.

![Python](https://img.shields.io/badge/python-3.12-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)
![Language](https://img.shields.io/badge/language-Python-yellow)
[![CI](https://github.com/Aaronj87/bellowsflow/actions/workflows/ci.yml/badge.svg)](https://github.com/Aaronj87/bellowsflow/actions/workflows/ci.yml)

![BellowsFlow editor with the Lead Qualification workflow loaded](docs/screenshots/01-editor.png)

## Overview

Tools like n8n and Zapier are powerful, but they are heavy to self-host for small jobs, and their AI steps are hard to rehearse safely: you find out what a workflow does by running it against real services. BellowsFlow is a compact, single-machine alternative built around two ideas. First, simulation is a first-class mode: a simulated run never calls an AI provider, never sends an HTTP request, and never sends anything, and simulated output is labeled SIMULATED everywhere it appears. Second, every run is debuggable: each node execution records its inputs, outputs, duration, token counts, and errors, so a failed run shows exactly which step broke and what it saw.

Workflows are plain JSON, validated against a schema before they run. A built-in health check statically analyzes a workflow for broken references, unreachable nodes, and disconnected steps before you waste a run on it. A cost estimator separates ESTIMATED costs (from node configuration) from MEASURED costs (from real, non-simulation runs) and never mixes the two.

## Key features

- **Visual editor**: drag-and-drop canvas with a node palette, zoom, an inspector for per-node configuration, and `{{node.output}}` references between steps.
- **11 node types**: manual trigger, text input, AI model, HTTP request, JSON parse, transform, condition, human approval, delay, format output, and end.
- **Simulation mode**: rehearsal runs that never touch the network. AI and HTTP nodes return labeled stubs. Simulation is the default.
- **Real runs**: AI nodes call any OpenAI-compatible endpoint you configure (a local model server works); HTTP nodes run under an SSRF guard that blocks private and local network targets unless you explicitly allow them for that run.
- **Human approvals**: a workflow can pause at an approval node and wait for a person to approve or reject in the Approvals tab before continuing.
- **Health check**: static analysis that catches bad node references, unreachable nodes, and disconnected steps, with findings marked verified or advisory.
- **Cost estimator**: per-node cost breakdown with ESTIMATED and MEASURED kept separate and labeled.
- **Runs debugger**: full history with per-node execution records, inputs and outputs, durations, and final output. Runs can be canceled and exported.
- **Templates and assistant**: eight ready-made templates (lead qualification, support classification, document extraction, email drafting with approval, and more), import and export as JSON, and an assistant that drafts a workflow from a plain-language description for your review. Drafts are never auto-saved or auto-run.
- **Admin token**: state-changing API calls require a token. Set `BELLOWSFLOW_ADMIN_TOKEN`; without one, the app uses a clearly labeled demo token and says so in the UI.

## Installation and Quick Start

Requirements: Python 3.12 (CI uses 3.12) and Git. The only runtime dependency is Flask.

### Linux and macOS

```bash
git clone https://github.com/Aaronj87/bellowsflow.git
cd bellowsflow
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

Or the launcher, which creates the virtualenv on first run:

```bash
bash run.sh
```

### Windows PowerShell

```powershell
git clone https://github.com/Aaronj87/bellowsflow.git
cd bellowsflow
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
```

Or simply:

```powershell
.\run.ps1
```

Then open **http://127.0.0.1:5860**. To load the templates and demo workflows, click the seed action in the UI or run:

```bash
curl -X POST http://127.0.0.1:5860/api/demo/seed
```

### Environment variables

| Variable | Required | Purpose |
| --- | --- | --- |
| `BELLOWSFLOW_PORT` | No | Port to bind (default 5860). |
| `BELLOWSFLOW_ADMIN_TOKEN` | Recommended | Token required for state-changing API calls. If unset, a labeled demo token is used so the app works out of the box; set a real one for anything beyond a local demo. |

AI provider credentials are never stored in workflows. An AI node names an environment variable, and the key is read from the environment at run time.

## Using BellowsFlow

**Start from a template.** Open the Templates tab, pick one (Lead Qualification is a good first run), and open it in the Editor.

**Run it in simulation.** In the Editor's Run panel, leave Simulation mode on and click Run workflow. Open the Runs tab to see every node's inputs, outputs, and timing, plus the final output.

**Check health and cost.** Run Analyze workflow in the Editor to statically check the graph. Try it on "Demo: Broken Referral Workflow", which ships with intentional errors for the checker to find. The Estimate panel shows the projected cost per run, per day, and per month, labeled ESTIMATED until real runs provide MEASURED figures.

**Approve a step.** Run "Email Drafting with Human Approval" in real mode (or simulation) and watch it pause; the Approvals tab is where a person approves or rejects it.

**Go real when ready.** Configure an AI node with an OpenAI-compatible provider base URL, a model, and the name of an environment variable holding the key, then uncheck Simulation mode. Real HTTP requests stay blocked from local network targets unless you check the per-run allow option.

## Screenshots

Template gallery with eight starter workflows:

![Templates](docs/screenshots/02-templates.png)

Runs history with per-node execution records:

![Runs](docs/screenshots/03-runs.png)

Workflow library after seeding:

![Workflows](docs/screenshots/04-workflows.png)

## Technology stack

- Python 3.12, Flask 3, SQLite
- Vanilla HTML, CSS, and JavaScript editor (no build step, no frontend framework)
- pytest for tests, GitHub Actions for CI

## Architecture

- `app.py` is the Flask application and REST API, including the admin-token check.
- `bellowsflow/engine.py` executes workflow graphs and records node executions. `bellowsflow/nodes.py` implements the 11 node types, including the simulation behavior and the provider client.
- `bellowsflow/schema.py` validates workflow JSON. `bellowsflow/health.py` is the static analyzer. `bellowsflow/estimator.py` computes labeled cost estimates.
- `bellowsflow/templating.py` handles `{{node.output}}` references, `bellowsflow/assistant.py` drafts workflows from descriptions, `bellowsflow/seed.py` installs templates and demo workflows, and `bellowsflow/db.py` is the SQLite layer.
- `bellowsflow/security.py` holds the SSRF guard for HTTP nodes. See `docs/architecture.md`, `docs/workflow-format.md`, and `docs/creating-a-node-type.md`.

## API summary

| Endpoint | Purpose |
| --- | --- |
| `GET/POST /api/workflows`, `GET/PUT/DELETE /api/workflows/<id>`, `POST /api/workflows/<id>/duplicate` | Workflow CRUD |
| `POST /api/workflows/import`, `GET /api/workflows/<id>/export` | JSON import and export |
| `POST /api/workflows/<id>/health`, `GET /api/workflows/<id>/estimate` | Static analysis and cost estimate |
| `POST /api/workflows/<id>/runs`, `GET /api/runs`, `GET /api/runs/<id>`, `POST /api/runs/<id>/cancel` | Execute and inspect runs |
| `GET /api/approvals`, `POST /api/approvals/<id>/decide` | Human approval queue |
| `POST /api/assistant/generate` | Draft a workflow from a description |
| `GET /api/templates`, `POST /api/demo/seed` | Templates and demo data |

## Running the tests

```bash
python -m pytest -q
```

The suite (37 tests) covers the API, workflow execution, approvals, the estimator, validation and health checks, simulation behavior, and SSRF protections.

## Security and privacy

- **Local-first**: binds to 127.0.0.1 by default, no accounts, no telemetry. Workflows and runs live in a local SQLite database.
- **Simulation cannot leak**: in simulation mode the engine never opens a network connection, so rehearsing a workflow cannot send email, call an API, or spend money.
- **SSRF guard**: HTTP nodes block private, loopback, and link-local targets unless the operator explicitly allows local network targets for that specific real run.
- **Credentials by reference**: workflows store the name of an environment variable, never a key value, and run records redact secret-looking values.
- **Admin token** gates state-changing calls. The fallback demo token is labeled in the UI and in `/api/meta`; set `BELLOWSFLOW_ADMIN_TOKEN` for real use.
- See [SECURITY.md](SECURITY.md) for the threat model.

## Current limitations

- Single-user, single-machine tool. The server is Flask's built-in development server; there is no multi-user auth, scheduling, or webhook triggers.
- Simulated AI responses are stubs, not model output. They verify wiring and logic, not answer quality.
- Real AI runs require an OpenAI-compatible endpoint you provide; no provider is bundled.
- Cost figures for real providers are estimates based on configured per-node rates, not billing data.

## License

MIT. See [LICENSE](LICENSE).
