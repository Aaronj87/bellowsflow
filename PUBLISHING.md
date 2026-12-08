# Publishing Checklist

Nothing in this folder has been published. Work through this list before
anything goes public.

## Before publishing

- [x] **Rename the project. RESOLVED 2026-12-08.** The working name
      "FlowForge AI" was AVOID per `NAME-CHECK-2026-12-08.md` (Node-RED
      company history, live same-name products, PyPI packages). After a
      round 2 deep screen, the project was renamed to **BellowsFlow**,
      the only fully CLEAR name found. Folder, package, env vars
      (`BELLOWSFLOW_*`), page title, and docs all renamed. Suggested
      repository name: `bellowsflow`. A USPTO trademark and domain
      check is still worth running before a public launch.
- [ ] Run the full test suite and the demo smoke test on a clean
      checkout.
- [ ] Set a real `BELLOWSFLOW_ADMIN_TOKEN` in any screenshot or demo
      recording so the demo token is not shown as normal practice.
- [ ] Confirm no database file, `.venv`, or `__pycache__` is committed
      (`.gitignore` covers these).

## Screenshots and demo TODOs

- [ ] Capture `docs/screenshots/editor.png` (canvas with the support
      classification template open)
- [ ] Capture `docs/screenshots/approvals.png` (a pending approval from
      the email template, simulation)
- [ ] Capture `docs/screenshots/debugger.png` (a finished run with a
      node execution expanded)
- [ ] Capture `docs/screenshots/health.png` (findings for the broken
      demo workflow)
- [ ] Optional: a short GIF of a simulation run finishing

## Repository settings (suggested)

- **Name / repository:** `bellowsflow`
- **Description:** "BellowsFlow: local-first visual workflow automation
  for AI business processes: drag-and-drop nodes, human approvals,
  simulation mode, and per-run cost tracking. One Python process, one
  SQLite file."
- **Topics:** `workflow-automation`, `visual-programming`, `ai-agents`,
  `human-in-the-loop`, `flask`, `sqlite`, `low-code`, `openai-compatible`,
  `local-first`
- **License:** MIT (already in `LICENSE`)

## After publishing

- [ ] Verify the README quickstart works from a fresh clone.
- [ ] Check that the template gallery seeds and all 8 templates complete
      in simulation mode.
