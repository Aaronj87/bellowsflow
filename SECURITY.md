# Security

BellowsFlow is a local-first tool that binds to 127.0.0.1. It is designed
for a single user on their own machine. This document describes the
threat model as implemented, including its limits.

## SSRF guard

The `http_request` node can reach arbitrary URLs in real runs, which
makes it the main server-side request forgery surface. Before any real
request:

- Only `http` and `https` schemes are allowed.
- The hostname is resolved, and **every** resolved address is checked.
  If any address is loopback, private (RFC 1918), link-local, reserved,
  multicast, or unspecified, the request is blocked before anything is
  sent.
- The block can be lifted per run with the run's **Allow local network
  targets** flag, which exists so you can call services on your own
  machine or LAN. It is off by default and is recorded on the run.

Known limit: the check resolves the hostname and then the HTTP client
resolves it again, so a DNS rebinding attack between the two lookups is
not fully prevented. Do not expose this app to untrusted users or
networks.

Simulation mode never sends HTTP requests at all, and never calls AI
providers.

## No code evaluation

Workflows are data, never code:

- The `transform` node supports a fixed list of operations (pick, rename,
  template, concat, upper, lower, trim, length, split, join, default,
  to_json). Unknown operations are errors. There is no expression
  language and no `eval`/`exec` anywhere in the engine.
- Template references (`{{node.output.field}}`, `{{input.field}}`) only
  read values from the current run. They cannot call functions or access
  the filesystem or environment.

## Secret handling

- API keys are **never** stored in workflow JSON, the database, run
  records, or exports. An AI node stores only the *name* of an
  environment variable (`api_key_env`); the key is read from the process
  environment at run time and sent only to the configured provider.
  A test verifies the key string appears nowhere in the database file or
  in exports after a real run.
- HTTP node headers come from workflow config, so do not put live
  credentials in headers of workflows you share.

## Approvals and the admin token

- Deciding an approval (approve or reject) requires the admin token in
  the `X-Admin-Token` header. Reading workflows, runs, and approvals
  does not.
- The token comes from `BELLOWSFLOW_ADMIN_TOKEN`. When it is unset, the
  app falls back to the documented local demo token `demo-admin-token`,
  and the UI pre-fills it. That fallback exists so the demo works with
  zero setup on a local machine. **Set `BELLOWSFLOW_ADMIN_TOKEN` to a real
  value for any use beyond a throwaway local demo.**
- An approval is bound to one run and one payload. Decisions are applied
  with a single atomic database update that only matches a still-pending
  approval, so an approval cannot be decided twice, and the API returns
  409 for a second decision, for deciding an approval on a finished run,
  and for cancelling a finished run.
- Approvals expire after the node's configured TTL; an expired approval
  auto-rejects the node and fails the run.

## Untrusted content and escaping

Workflow names, node configs, AI responses, HTTP response bodies, and
approval payloads are all untrusted content. The frontend renders them
through an escaping helper (`esc()` in `static/app.js`) or `textContent`,
never as raw HTML. The canned and simulated responses are labeled as
such everywhere they appear.

## Demo isolation

Demo mode seeds template workflows and one deliberately broken workflow
into the same local database; it makes no network calls. Simulation runs
are flagged in the database (`simulation` on the run record) and in every
export, so simulated results cannot be mistaken for real ones later.

## Reporting

This is a local project; report issues to the repository owner.
