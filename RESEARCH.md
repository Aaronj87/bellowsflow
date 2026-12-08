# Research Notes: FlowForge AI (working name)
Date: 2026-12-08

> **Rename note (2026-12-08):** This project was renamed from FlowForge
> AI to **BellowsFlow** after the name screens in
> `NAME-CHECK-2026-12-08.md`. The research below is kept as written at
> the time, under the original working name.

## Competitor scan

| Product | What it is | How this project differs |
|---|---|---|
| **n8n** | Full workflow automation platform, hundreds of integrations, fair-code license, server or cloud deployment. | FlowForge is a single local app with one SQLite file and no integration catalog. It is deliberately tiny: 11 node types, zero build step, and simulation mode as a first-class way to run. |
| **Node-RED** | Flow-based programming tool from the Node-RED project (now FlowFuse), huge node ecosystem, runs everywhere. | FlowForge is AI-process specific: AI model and human approval are built-in node types with cost tracking and an approvals queue, not community nodes. No runtime beyond Python + Flask. |
| **Langflow** | Visual builder for LangChain-style AI pipelines and agents. | FlowForge is not a LangChain wrapper. Its graph is a plain versioned JSON format with a small safe transform set (no arbitrary code), plus run records, approvals, and cost accounting built in. |
| **Flowise** | Visual LLM app builder (LangChainJS), chatflows and agentflows. | Same distinction as Langflow, plus FlowForge's center of gravity is business-process runs with human approval and measured costs, not chat apps. |
| **Dify** | Full LLM app platform: workflows, RAG, agent tooling, hosted or self-hosted with multiple services. | FlowForge has no RAG, no vector store, no multi-service stack. One process, one file database, runs on a laptop in seconds. |

## Honest differentiation (only what the built app actually does)

1. **Tiny local-first engine.** Flask + SQLite + vanilla JS. No build step,
   no Node, no Docker requirement. The whole state is one SQLite file.
2. **AI and human approval as first-class nodes.** The `ai_model` node
   speaks to any OpenAI-compatible endpoint with per-node pricing; the
   `human_approval` node pauses a run, shows the exact payload in an
   approvals queue, and resumes the same run on a decision.
3. **Simulation mode that never touches external services.** Simulated runs
   send no HTTP requests and call no AI provider (proven by tests with a
   recording mock server). Outputs are labeled SIMULATED in the UI, the run
   history, and exports.
4. **Estimated vs measured costs, kept separate.** The Cost Estimator
   projects costs from node pricing and expected token counts (labeled
   ESTIMATED); measured averages come only from real run records (labeled
   MEASURED). The two are never blended.
5. **Workflow Health Analyzer.** Static checks split into VERIFIED problems
   (schema errors, cycles, unreachable or disconnected nodes, missing
   required config, references to nonexistent nodes) and ADVISORY items
   (no error handling on AI/HTTP nodes, expensive AI nodes, approval nodes
   with no or long expiry, long delays).
6. **A debugger built on recorded evidence.** Every node execution stores
   resolved inputs, outputs, duration, attempts, branch taken, tokens, and
   cost, and the run view generates troubleshooting suggestions from that
   evidence only.

## Name research
See NAME-CHECK-2026-12-08.md. Short version: "FlowForge" is AVOID. It was
the original name of the Node-RED company (now FlowFuse) and is used by
several live products and packages. The project keeps the working name
locally until Aaron picks a replacement; FlowAnvil was the cleanest
alternative screened.
