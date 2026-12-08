"use strict";
/* BellowsFlow frontend: editor canvas, inspector, runs debugger,
   approvals. Vanilla JS, no build step. All workflow/user content is
   rendered through esc() or textContent - never as raw HTML. */

const $ = (sel) => document.querySelector(sel);
const esc = (v) => String(v == null ? "" : v)
  .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
  .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
const fmt$ = (n) => "$" + Number(n || 0).toFixed(4);
const fmtMs = (ms) => ms == null ? "-" : (ms >= 1000 ? (ms / 1000).toFixed(2) + "s" : Math.round(ms) + "ms");
const fmtTs = (ts) => ts == null ? "-" : new Date(Number(ts) * 1000).toLocaleString();

async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
    ...opts,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || ("HTTP " + res.status));
  return data;
}

/* ------------------------------------------------------------ node metadata */
const NODE_META = {
  manual_trigger: { label: "Manual Trigger", color: "#4ade80", fields: [] },
  text_input: { label: "Text Input", color: "#38bdf8", fields: [
    { k: "value", label: "Value (supports {{node.output}} references)", type: "textarea", rows: 4 },
  ]},
  ai_model: { label: "AI Model", color: "#a78bfa", fields: [
    { k: "provider_base_url", label: "Provider base URL (OpenAI-compatible, blank = simulation only)", type: "text", ph: "http://localhost:11434/v1" },
    { k: "model", label: "Model", type: "text", ph: "gpt-4o-mini" },
    { k: "api_key_env", label: "API key environment variable name (never the key itself)", type: "text", ph: "OPENAI_API_KEY" },
    { k: "system_prompt", label: "System prompt", type: "textarea", rows: 2 },
    { k: "prompt", label: "Prompt (supports {{node.output}} references)", type: "textarea", rows: 4 },
    { k: "simulated_response", label: "Simulated response (used in simulation mode)", type: "textarea", rows: 3 },
    { k: "temperature", label: "Temperature", type: "number", step: "0.1" },
    { k: "est_input_tokens", label: "Expected input tokens (cost estimate)", type: "number" },
    { k: "est_output_tokens", label: "Expected output tokens (cost estimate)", type: "number" },
    { k: "price_input_per_1m", label: "Price per 1M input tokens ($)", type: "number", step: "0.01" },
    { k: "price_output_per_1m", label: "Price per 1M output tokens ($)", type: "number", step: "0.01" },
    { k: "timeout_seconds", label: "Timeout (seconds)", type: "number" },
    { k: "retries", label: "Retries on failure", type: "number" },
    { k: "on_error", label: "On error", type: "select", options: ["stop", "continue"] },
  ]},
  http_request: { label: "HTTP Request", color: "#60a5fa", fields: [
    { k: "method", label: "Method", type: "select", options: ["GET", "POST", "PUT", "PATCH", "DELETE"] },
    { k: "url", label: "URL (supports {{node.output}} references)", type: "text" },
    { k: "headers", label: "Headers (JSON object)", type: "json" },
    { k: "body", label: "Body", type: "textarea", rows: 3 },
    { k: "simulated_body", label: "Simulated response body (simulation mode only)", type: "textarea", rows: 3 },
    { k: "timeout_seconds", label: "Timeout (seconds)", type: "number" },
    { k: "retries", label: "Retries on failure", type: "number" },
    { k: "on_error", label: "On error", type: "select", options: ["stop", "continue"] },
  ]},
  json_parse: { label: "JSON Parse", color: "#fbbf24", fields: [
    { k: "input", label: "Input reference (blank = upstream output)", type: "text", ph: "{{fetch.output.body}}" },
    { k: "on_error", label: "On error", type: "select", options: ["stop", "continue"] },
  ]},
  transform: { label: "Transform", color: "#fb923c", fields: [
    { k: "input", label: "Input reference (blank = upstream output)", type: "text", ph: "{{parse.output}}" },
    { k: "operations", label: "Operations (JSON list: pick, rename, template, concat, upper, lower, trim, length, split, join, default, to_json)", type: "json", rows: 6 },
    { k: "on_error", label: "On error", type: "select", options: ["stop", "continue"] },
  ]},
  condition: { label: "Condition", color: "#f472b6", fields: [
    { k: "left", label: "Left value (reference or text)", type: "text", ph: "{{parse.output.score}}" },
    { k: "operator", label: "Operator", type: "select", options: ["equals", "not_equals", "contains", "not_contains", "greater_than", "less_than", "greater_or_equal", "less_or_equal", "empty", "not_empty", "is_true"] },
    { k: "right", label: "Right value", type: "text" },
  ]},
  human_approval: { label: "Human Approval", color: "#ff6b6b", fields: [
    { k: "message", label: "Message shown to the approver", type: "textarea", rows: 2 },
    { k: "payload", label: "Payload to approve (reference; blank = upstream output)", type: "text", ph: "{{draft.output.text}}" },
    { k: "ttl_seconds", label: "Approval expiry (seconds)", type: "number" },
  ]},
  delay: { label: "Delay", color: "#94a3b8", fields: [
    { k: "seconds", label: "Seconds (max 60; skipped in simulation)", type: "number" },
  ]},
  format_output: { label: "Format Output", color: "#39d0c4", fields: [
    { k: "format", label: "Format", type: "select", options: ["text", "markdown", "json"] },
    { k: "template", label: "Template (supports {{node.output}} references)", type: "textarea", rows: 4 },
  ]},
  end: { label: "End", color: "#34d399", fields: [
    { k: "input", label: "Final output reference (blank = upstream output)", type: "text" },
  ]},
};
const NODE_H = 58, NODE_W = 184;

function outPorts(type) { return type === "condition" ? ["true", "false"] : ["out"]; }
function portY(type, port) {
  if (type === "condition") return port === "true" ? 18 : 40;
  return 29;
}

/* ------------------------------------------------------------ editor state */
let definition = freshDefinition();
let currentWorkflowId = null;
let selectedNodeId = null;
let selectedEdgeIdx = null;
let view = { x: 20, y: 20, zoom: 1 };
let nodeSeq = 1;

function freshDefinition() {
  return {
    format_version: 1,
    nodes: [
      { id: "trigger", type: "manual_trigger", name: "Start", config: {}, position: { x: 60, y: 160 } },
      { id: "end", type: "end", name: "End", config: {}, position: { x: 420, y: 160 } },
    ],
    edges: [{ from_node: "trigger", from_port: "out", to_node: "end" }],
  };
}
function nodeById(id) { return definition.nodes.find((n) => n.id === id); }

/* ------------------------------------------------------------ view switching */
document.querySelectorAll(".tab").forEach((tab) => {
  tab.addEventListener("click", () => switchView(tab.dataset.view));
});
function switchView(name) {
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.dataset.view === name));
  document.querySelectorAll(".view").forEach((v) => v.classList.toggle("active", v.id === "view-" + name));
  if (name === "workflows") loadWorkflowList();
  if (name === "templates") loadTemplates();
  if (name === "runs") loadRunList();
  if (name === "approvals") loadApprovals();
}

/* ------------------------------------------------------------ palette */
function buildPalette() {
  const box = $("#palette-items");
  box.innerHTML = "";
  for (const [type, meta] of Object.entries(NODE_META)) {
    const b = document.createElement("button");
    b.className = "palette-item";
    b.style.borderLeftColor = meta.color;
    b.innerHTML = `<span class="dot" style="background:${meta.color}"></span>${esc(meta.label)}`;
    b.addEventListener("click", () => {
      const rect = $("#canvas").getBoundingClientRect();
      addNode(type, (rect.width / 2 - view.x) / view.zoom - NODE_W / 2,
              (rect.height / 2 - view.y) / view.zoom - NODE_H / 2);
    });
    b.addEventListener("pointerdown", (e) => startPaletteDrag(e, type));
    box.appendChild(b);
  }
}
function startPaletteDrag(e, type) {
  const canvas = $("#canvas");
  const onUp = (ev) => {
    window.removeEventListener("pointerup", onUp);
    const rect = canvas.getBoundingClientRect();
    if (ev.clientX >= rect.left && ev.clientX <= rect.right &&
        ev.clientY >= rect.top && ev.clientY <= rect.bottom) {
      addNode(type, (ev.clientX - rect.left - view.x) / view.zoom - 20,
              (ev.clientY - rect.top - view.y) / view.zoom - 20);
    }
  };
  window.addEventListener("pointerup", onUp);
}
function addNode(type, x, y) {
  const id = type.replace(/[^a-z]/g, "").slice(0, 10) + "_" + (nodeSeq++);
  const node = { id, type, name: NODE_META[type].label, config: defaultConfig(type),
                 position: { x: Math.max(10, x), y: Math.max(10, y) } };
  definition.nodes.push(node);
  selectNode(id);
  renderCanvas();
}
function defaultConfig(type) {
  switch (type) {
    case "text_input": return { value: "" };
    case "ai_model": return { prompt: "", model: "demo-model", est_input_tokens: 300, est_output_tokens: 120, price_input_per_1m: 0, price_output_per_1m: 0 };
    case "http_request": return { method: "GET", url: "https://api.example.com/data" };
    case "json_parse": return { input: "" };
    case "transform": return { operations: [{ op: "pick", path: "field" }] };
    case "condition": return { left: "", operator: "equals", right: "" };
    case "human_approval": return { message: "Approve this action?", ttl_seconds: 3600 };
    case "delay": return { seconds: 5 };
    case "format_output": return { format: "text", template: "" };
    default: return {};
  }
}

/* ------------------------------------------------------------ canvas render */
const canvas = $("#canvas"), world = $("#world"), nodesEl = $("#nodes"), edgesEl = $("#edges");

function applyView() {
  world.style.transform = `translate(${view.x}px, ${view.y}px) scale(${view.zoom})`;
  $("#zoom-label").textContent = Math.round(view.zoom * 100) + "%";
}
function edgePath(x1, y1, x2, y2) {
  const dx = Math.max(45, Math.abs(x2 - x1) / 2);
  return `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`;
}
function renderCanvas() {
  applyView();
  nodesEl.innerHTML = "";
  for (const node of definition.nodes) {
    const meta = NODE_META[node.type] || { label: node.type, color: "#888" };
    const el = document.createElement("div");
    el.className = "node" + (node.id === selectedNodeId ? " selected" : "");
    el.dataset.id = node.id;
    el.style.left = node.position.x + "px";
    el.style.top = node.position.y + "px";
    el.style.borderTopColor = meta.color;
    el.innerHTML =
      `<div class="run-status"></div>` +
      `<div class="node-head">${esc(node.name || node.id)}</div>` +
      `<div class="node-type">${esc(meta.label)} &middot; ${esc(node.id)}</div>` +
      `<div class="port port-in" data-port="in" title="input"></div>`;
    for (const port of outPorts(node.type)) {
      const p = document.createElement("div");
      p.className = "port port-out";
      p.dataset.port = port;
      p.title = "output: " + port;
      p.style.top = (portY(node.type, port) - 7) + "px";
      el.appendChild(p);
      if (node.type === "condition") {
        const lab = document.createElement("div");
        lab.className = "port-label";
        lab.style.top = (portY(node.type, port) - 6) + "px";
        lab.textContent = port;
        el.appendChild(lab);
      }
    }
    el.querySelector(".node-head").addEventListener("pointerdown", (e) => startNodeDrag(e, node));
    el.addEventListener("pointerdown", () => selectNode(node.id));
    el.querySelector(".port-in").addEventListener("pointerup", (e) => finishConnect(e, node.id));
    el.querySelectorAll(".port-out").forEach((p) =>
      p.addEventListener("pointerdown", (e) => startConnect(e, node, p.dataset.port)));
    nodesEl.appendChild(el);
  }
  renderEdges();
}
function renderEdges(tempPath) {
  let html = "";
  definition.edges.forEach((edge, i) => {
    const a = nodeById(edge.from_node), b = nodeById(edge.to_node);
    if (!a || !b) return;
    const x1 = a.position.x + NODE_W, y1 = a.position.y + portY(a.type, edge.from_port || "out");
    const x2 = b.position.x, y2 = b.position.y + 29;
    const color = edge.from_port === "true" ? "var(--ok)" : edge.from_port === "false" ? "var(--danger)" : "var(--accent2)";
    html += `<path d="${edgePath(x1, y1, x2, y2)}" style="stroke:${color}" stroke-width="2.4" fill="none" data-edge="${i}" class="${i === selectedEdgeIdx ? "selected" : ""}"/>`;
  });
  if (tempPath) html += `<path d="${tempPath}" style="stroke:var(--accent)" stroke-width="2.4" fill="none" stroke-dasharray="6 4"/>`;
  edgesEl.innerHTML = html;
  edgesEl.querySelectorAll("path[data-edge]").forEach((p) => {
    p.addEventListener("click", (e) => {
      e.stopPropagation();
      selectedEdgeIdx = Number(p.dataset.edge);
      renderEdges();
    });
  });
}
function toWorld(e) {
  const rect = canvas.getBoundingClientRect();
  return { x: (e.clientX - rect.left - view.x) / view.zoom,
           y: (e.clientY - rect.top - view.y) / view.zoom };
}

/* ------------------------------------------------------------ interactions */
let dragState = null;
function startNodeDrag(e, node) {
  if (e.button !== 0) return;
  e.preventDefault();
  const start = toWorld(e);
  dragState = { kind: "node", node, dx: start.x - node.position.x, dy: start.y - node.position.y };
}
canvas.addEventListener("pointerdown", (e) => {
  if (e.target === canvas || e.target === world || e.target === edgesEl) {
    dragState = { kind: "pan", sx: e.clientX - view.x, sy: e.clientY - view.y };
    selectedEdgeIdx = null;
    renderEdges();
  }
});
canvas.addEventListener("pointermove", (e) => {
  if (!dragState) return;
  if (dragState.kind === "pan") {
    view.x = e.clientX - dragState.sx;
    view.y = e.clientY - dragState.sy;
    applyView();
  } else if (dragState.kind === "node") {
    const w = toWorld(e);
    dragState.node.position.x = Math.max(0, w.x - dragState.dx);
    dragState.node.position.y = Math.max(0, w.y - dragState.dy);
    const el = nodesEl.querySelector(`[data-id="${dragState.node.id}"]`);
    if (el) { el.style.left = dragState.node.position.x + "px"; el.style.top = dragState.node.position.y + "px"; }
    renderEdges();
  } else if (dragState.kind === "connect") {
    const w = toWorld(e);
    const a = dragState.node;
    renderEdges(edgePath(a.position.x + NODE_W, a.position.y + portY(a.type, dragState.port), w.x, w.y));
  }
});
window.addEventListener("pointerup", () => { dragState = null; renderEdges(); });

let connectState = null;
function startConnect(e, node, port) {
  e.preventDefault(); e.stopPropagation();
  connectState = { node, port };
  dragState = { kind: "connect", node, port };
}
function finishConnect(e, targetId) {
  if (!connectState) return;
  const from = connectState.node, port = connectState.port;
  connectState = null;
  if (from.id === targetId) return;
  const exists = definition.edges.some((ed) =>
    ed.from_node === from.id && ed.from_port === port && ed.to_node === targetId);
  if (!exists) {
    definition.edges.push({ from_node: from.id, from_port: port, to_node: targetId });
  }
  renderCanvas();
}

canvas.addEventListener("wheel", (e) => {
  e.preventDefault();
  const rect = canvas.getBoundingClientRect();
  const mx = e.clientX - rect.left, my = e.clientY - rect.top;
  const old = view.zoom;
  view.zoom = Math.min(2, Math.max(0.25, old * (e.deltaY < 0 ? 1.1 : 0.9)));
  view.x = mx - (mx - view.x) * (view.zoom / old);
  view.y = my - (my - view.y) * (view.zoom / old);
  applyView();
}, { passive: false });

$("#zoom-in").addEventListener("click", () => { view.zoom = Math.min(2, view.zoom * 1.15); applyView(); });
$("#zoom-out").addEventListener("click", () => { view.zoom = Math.max(0.25, view.zoom / 1.15); applyView(); });
$("#zoom-reset").addEventListener("click", () => { view = { x: 20, y: 20, zoom: 1 }; applyView(); });

document.addEventListener("keydown", (e) => {
  const tag = (document.activeElement || {}).tagName;
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
  if ((e.key === "Delete" || e.key === "Backspace") && selectedEdgeIdx != null) {
    definition.edges.splice(selectedEdgeIdx, 1);
    selectedEdgeIdx = null;
    renderCanvas();
  }
});

/* ------------------------------------------------------------ inspector */
function selectNode(id) {
  selectedNodeId = id;
  renderCanvasSelection();
  renderInspector();
}
function renderCanvasSelection() {
  nodesEl.querySelectorAll(".node").forEach((el) =>
    el.classList.toggle("selected", el.dataset.id === selectedNodeId));
}
function renderInspector() {
  const node = nodeById(selectedNodeId);
  $("#inspector-empty").classList.toggle("hidden", !!node);
  $("#inspector-node").classList.toggle("hidden", !node);
  if (!node) return;
  const meta = NODE_META[node.type];
  $("#insp-title").textContent = meta.label;
  $("#insp-name").value = node.name || "";
  $("#insp-id").value = node.id;
  const box = $("#insp-fields");
  box.innerHTML = "";
  for (const f of meta.fields) {
    const wrap = document.createElement("div");
    const val = node.config[f.k];
    if (f.type === "select") {
      wrap.innerHTML = `<label>${esc(f.label)}</label>`;
      const sel = document.createElement("select");
      for (const opt of f.options) {
        const o = document.createElement("option");
        o.value = opt; o.textContent = opt;
        if (val === opt) o.selected = true;
        sel.appendChild(o);
      }
      sel.addEventListener("change", () => { node.config[f.k] = sel.value; });
      wrap.appendChild(sel);
    } else if (f.type === "json") {
      wrap.innerHTML = `<label>${esc(f.label)}</label>`;
      const ta = document.createElement("textarea");
      ta.rows = f.rows || 4;
      ta.value = val === undefined ? "" : JSON.stringify(val, null, 1);
      ta.placeholder = "JSON";
      ta.addEventListener("change", () => {
        try { node.config[f.k] = JSON.parse(ta.value || "null"); ta.style.borderColor = ""; }
        catch (err) { ta.style.borderColor = "var(--danger)"; alert("Invalid JSON: " + err.message); }
      });
      wrap.appendChild(ta);
    } else if (f.type === "textarea") {
      wrap.innerHTML = `<label>${esc(f.label)}</label>`;
      const ta = document.createElement("textarea");
      ta.rows = f.rows || 3;
      ta.value = val == null ? "" : String(val);
      if (f.ph) ta.placeholder = f.ph;
      ta.addEventListener("input", () => { node.config[f.k] = ta.value; });
      wrap.appendChild(ta);
    } else {
      wrap.innerHTML = `<label>${esc(f.label)}</label>`;
      const inp = document.createElement("input");
      inp.type = f.type;
      if (f.step) inp.step = f.step;
      if (f.ph) inp.placeholder = f.ph;
      inp.value = val == null ? "" : val;
      inp.addEventListener("input", () => {
        node.config[f.k] = f.type === "number" ? (inp.value === "" ? undefined : Number(inp.value)) : inp.value;
      });
      wrap.appendChild(inp);
    }
    box.appendChild(wrap);
  }
}
$("#insp-name").addEventListener("input", () => {
  const node = nodeById(selectedNodeId);
  if (node) { node.name = $("#insp-name").value; renderCanvas(); }
});
$("#insp-delete").addEventListener("click", () => {
  if (!selectedNodeId) return;
  definition.nodes = definition.nodes.filter((n) => n.id !== selectedNodeId);
  definition.edges = definition.edges.filter((e) => e.from_node !== selectedNodeId && e.to_node !== selectedNodeId);
  selectedNodeId = null;
  renderCanvas(); renderInspector();
});

/* ------------------------------------------------------------ workflow IO */
function setMsg(el, text, kind) { el.textContent = text; el.className = "msg " + (kind || ""); }
function loadDefinition(def, name, id) {
  definition = JSON.parse(JSON.stringify(def));
  definition.format_version = definition.format_version || 1;
  currentWorkflowId = id || null;
  $("#wf-name").value = name || "";
  selectedNodeId = null; selectedEdgeIdx = null;
  view = { x: 20, y: 20, zoom: 1 };
  renderCanvas(); renderInspector();
}
$("#wf-new").addEventListener("click", () => {
  loadDefinition(freshDefinition(), "", null);
  $("#draft-banner").classList.add("hidden");
});
async function saveWorkflow() {
  const name = $("#wf-name").value.trim() || "Untitled workflow";
  if (currentWorkflowId) {
    await api(`/api/workflows/${currentWorkflowId}`, {
      method: "PUT", body: JSON.stringify({ name, description: "", definition }),
    });
  } else {
    const wf = await api("/api/workflows", {
      method: "POST", body: JSON.stringify({ name, description: "", definition }),
    });
    currentWorkflowId = wf.id;
  }
  $("#draft-banner").classList.add("hidden");
}
$("#wf-save").addEventListener("click", async () => {
  try {
    await saveWorkflow();
    setMsg($("#run-msg"), "Saved.", "ok");
  } catch (err) { setMsg($("#run-msg"), err.message, "error"); }
});
$("#wf-export").addEventListener("click", () => {
  const payload = { name: $("#wf-name").value || "workflow", description: "", definition };
  const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = (payload.name || "workflow").replace(/[^\w-]+/g, "_") + ".json";
  a.click();
  URL.revokeObjectURL(a.href);
});
$("#wf-import").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  if (!file) return;
  try {
    const data = JSON.parse(await file.text());
    const def = data.definition || data;
    if (!def || !Array.isArray(def.nodes)) throw new Error("File has no workflow definition with a nodes list.");
    loadDefinition(def, data.name || file.name.replace(/\.json$/, ""), null);
    setMsg($("#run-msg"), "Imported as an unsaved draft. Review and save.", "ok");
  } catch (err) { setMsg($("#run-msg"), "Import failed: " + err.message, "error"); }
  e.target.value = "";
});

/* ------------------------------------------------------------ run controls */
let pollTimer = null, currentRunId = null;
$("#run-go").addEventListener("click", async () => {
  const msg = $("#run-msg");
  try {
    await saveWorkflow();
    const inputs = JSON.parse($("#run-inputs").value || "{}");
    const run = await api(`/api/workflows/${currentWorkflowId}/runs`, {
      method: "POST",
      body: JSON.stringify({ simulation: $("#run-sim").checked, allow_local_network: $("#run-local").checked, inputs }),
    });
    currentRunId = run.id;
    setMsg(msg, "Run started (" + run.id.slice(0, 8) + "). Opening the debugger...", "ok");
    switchView("runs");
    openRun(run.id);
  } catch (err) { setMsg(msg, err.message, "error"); }
});
function pollRun(runId) {
  clearInterval(pollTimer);
  pollTimer = setInterval(async () => {
    try {
      const run = await api(`/api/runs/${runId}`);
      renderRunDetail(run);
      applyRunStatusToCanvas(run.node_executions || []);
      if (["succeeded", "failed", "cancelled"].includes(run.status)) {
        clearInterval(pollTimer);
        refreshApprovalBadge();
      }
    } catch (err) { clearInterval(pollTimer); }
  }, 1000);
}
function applyRunStatusToCanvas(execs) {
  const latest = {};
  for (const ex of execs) latest[ex.node_id] = ex.status;
  nodesEl.querySelectorAll(".node").forEach((el) => {
    const st = latest[el.dataset.id];
    el.className = el.className.replace(/st-\w+/g, "").trim();
    if (st) {
      el.classList.add("st-" + st);
      const badge = el.querySelector(".run-status");
      if (badge) badge.textContent = st;
    }
  });
}

/* ------------------------------------------------------------ health + cost */
function renderFindings(box, report) {
  if (!report.findings.length) {
    box.innerHTML = `<p class="msg ok">No findings. The workflow looks healthy.</p>`;
    return;
  }
  box.innerHTML = "";
  for (const f of report.findings) {
    const d = document.createElement("div");
    d.className = "finding " + f.level;
    d.innerHTML = `<span class="lvl">${esc(f.level)}</span> <strong>${esc(f.code)}</strong>` +
      (f.node_id ? ` &middot; node <code>${esc(f.node_id)}</code>` : "") +
      `<br>${esc(f.message)}`;
    d.addEventListener("click", () => { if (f.node_id && nodeById(f.node_id)) selectNode(f.node_id); });
    box.appendChild(d);
  }
}
$("#health-go").addEventListener("click", async () => {
  const box = $("#health-results");
  try {
    const report = await api("/api/health", { method: "POST", body: JSON.stringify({ definition }) });
    renderFindings(box, report);
  } catch (err) { box.innerHTML = `<p class="msg error">${esc(err.message)}</p>`; }
});
$("#est-go").addEventListener("click", async () => {
  const box = $("#est-results");
  if (!currentWorkflowId) { box.innerHTML = `<p class="msg error">Save the workflow first so measured history can be matched to it.</p>`; return; }
  try {
    const data = await api(`/api/workflows/${currentWorkflowId}/estimate?runs_per_day=${Number($("#est-runs").value || 1)}`);
    const e = data.estimated, m = data.measured;
    box.innerHTML =
      `<div class="kv">
        <div class="cell"><div class="k">Estimated / run</div><div class="v">${fmt$(e.cost_per_run)}</div></div>
        <div class="cell"><div class="k">Estimated / day</div><div class="v">${fmt$(e.cost_per_day)}</div></div>
        <div class="cell"><div class="k">Estimated / month</div><div class="v">${fmt$(e.cost_per_month)}</div></div>
        <div class="cell"><div class="k">Measured avg / run</div><div class="v">${m.average_cost_per_run == null ? "n/a" : fmt$(m.average_cost_per_run)}</div></div>
      </div>
      <p class="hint">ESTIMATED comes from node pricing and expected token settings. MEASURED is the average of ${m.runs_counted} real (non-simulation) runs. The two are never blended.</p>`;
  } catch (err) { box.innerHTML = `<p class="msg error">${esc(err.message)}</p>`; }
});

/* ------------------------------------------------------------ assistant */
$("#assistant-go").addEventListener("click", async () => {
  const msg = $("#assistant-msg");
  const provider = {};
  if ($("#assistant-base").value.trim()) {
    provider.base_url = $("#assistant-base").value.trim();
    provider.model = $("#assistant-model").value.trim();
    provider.api_key_env = $("#assistant-keyenv").value.trim();
  }
  try {
    const data = await api("/api/assistant/generate", {
      method: "POST",
      body: JSON.stringify({ description: $("#assistant-desc").value, provider }),
    });
    loadDefinition(data.definition, data.name || "AI draft", null);
    const banner = $("#draft-banner");
    banner.textContent = data.canned_demo
      ? "Canned demo: " + data.note
      : "AI-generated draft from " + (data.provider || "provider") + ". Review every node before saving. It has not been saved or run.";
    banner.classList.remove("hidden");
    setMsg(msg, "Draft loaded into the editor.", "ok");
  } catch (err) { setMsg(msg, err.message, "error"); }
});

/* ------------------------------------------------------------ workflows tab */
async function loadWorkflowList() {
  const box = $("#workflow-list");
  try {
    const rows = await api("/api/workflows");
    if (!rows.length) { box.innerHTML = `<p class="hint">No workflows yet. Seed the demo data from the Templates tab or build one in the Editor.</p>`; return; }
    box.innerHTML = `<table><tr><th>Name</th><th>Kind</th><th>Nodes</th><th>Updated</th><th></th></tr></table>`;
    const table = box.querySelector("table");
    for (const wf of rows) {
      const tr = document.createElement("tr");
      tr.innerHTML = `<td>${esc(wf.name)}</td><td>${wf.is_template ? "template" : "workflow"}</td>
        <td>${(wf.definition.nodes || []).length}</td><td>${esc(fmtTs(wf.updated_at))}</td>`;
      const actions = document.createElement("td");
      const mk = (label, fn) => { const b = document.createElement("button"); b.className = "btn"; b.textContent = label; b.addEventListener("click", fn); actions.appendChild(b); actions.append(" "); };
      mk("Open", () => { loadDefinition(wf.definition, wf.name, wf.id); switchView("editor"); });
      mk("Duplicate", async () => { await api(`/api/workflows/${wf.id}/duplicate`, { method: "POST" }); loadWorkflowList(); });
      mk("Export", async () => {
        const data = await api(`/api/workflows/${wf.id}/export`);
        const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = wf.name.replace(/[^\w-]+/g, "_") + ".json";
        a.click(); URL.revokeObjectURL(a.href);
      });
      mk("Delete", async () => {
        if (confirm("Delete workflow '" + wf.name + "'?")) { await api(`/api/workflows/${wf.id}`, { method: "DELETE" }); loadWorkflowList(); }
      });
      tr.appendChild(actions);
      table.appendChild(tr);
    }
  } catch (err) { box.innerHTML = `<p class="msg error">${esc(err.message)}</p>`; }
}

/* ------------------------------------------------------------ templates tab */
async function loadTemplates() {
  const box = $("#template-list");
  try {
    const templates = await api("/api/templates");
    box.innerHTML = "";
    for (const t of templates) {
      const card = document.createElement("div");
      card.className = "card";
      card.innerHTML = `<h4>${esc(t.name)}</h4><p>${esc(t.description)}</p>`;
      const b = document.createElement("button");
      b.className = "btn btn-accent";
      b.textContent = "Open as workflow";
      b.addEventListener("click", async () => {
        const wf = await api("/api/workflows", { method: "POST", body: JSON.stringify({ name: t.name, description: t.description, definition: t.definition }) });
        loadDefinition(wf.definition, wf.name, wf.id);
        switchView("editor");
      });
      card.appendChild(b);
      box.appendChild(card);
    }
  } catch (err) { box.innerHTML = `<p class="msg error">${esc(err.message)}</p>`; }
}
$("#seed-go").addEventListener("click", async () => {
  try {
    const data = await api("/api/demo/seed", { method: "POST" });
    const n = data.templates_created.length + data.workflows_created.length;
    setMsg($("#seed-msg"), n ? `Seeded ${data.templates_created.length} templates and ${data.workflows_created.length} demo workflow.` : "Demo data already seeded.", "ok");
    loadTemplates();
  } catch (err) { setMsg($("#seed-msg"), err.message, "error"); }
});

/* ------------------------------------------------------------ runs + debugger */
async function loadRunList() {
  const box = $("#run-list");
  try {
    const runs = await api("/api/runs");
    if (!runs.length) { box.innerHTML = `<p class="hint">No runs yet.</p>`; return; }
    box.innerHTML = `<table><tr><th>Started</th><th>Workflow</th><th>Status</th><th>Mode</th><th>Duration</th><th>Tokens</th><th>Cost</th></tr></table>`;
    const table = box.querySelector("table");
    for (const r of runs) {
      const tr = document.createElement("tr");
      tr.className = "clickable";
      tr.innerHTML = `<td>${esc(fmtTs(r.started_at))}</td><td>${esc(r.workflow_name || "")}</td>
        <td><span class="pill ${esc(r.status)}">${esc(r.status)}</span></td>
        <td>${r.simulation ? '<span class="sim-tag">SIMULATED</span>' : "real"}</td>
        <td>${fmtMs(r.duration_ms)}</td><td>${r.total_tokens || 0}</td><td>${fmt$(r.total_cost)}</td>`;
      tr.addEventListener("click", () => openRun(r.id));
      table.appendChild(tr);
    }
  } catch (err) { box.innerHTML = `<p class="msg error">${esc(err.message)}</p>`; }
}
async function openRun(runId) {
  currentRunId = runId;
  try {
    const run = await api(`/api/runs/${runId}`);
    renderRunDetail(run);
    if (["running", "queued", "waiting_approval"].includes(run.status)) pollRun(runId);
    else clearInterval(pollTimer);
  } catch (err) { /* surfaced in list */ }
}
function dump(v) {
  if (v === undefined || v === null) return "(none)";
  return typeof v === "string" ? v : JSON.stringify(v, null, 1);
}
function hintsFor(ex) {
  const hints = [];
  if (ex.status === "failed" && ex.error) {
    const err = ex.error;
    if (/timed out/i.test(err)) hints.push("This node timed out. Suggestion from evidence: raise timeout_seconds in the node config, or check that the endpoint is responding.");
    if (/Approval expired/i.test(err)) hints.push("The approval TTL elapsed with no decision. Suggestion from evidence: raise ttl_seconds on the approval node or decide faster from the Approvals tab.");
    if (/Approval rejected/i.test(err)) hints.push("A human rejected this payload. Suggestion from evidence: review the payload shown in the approval record before re-running.");
    if (/Reference to/i.test(err)) hints.push("A template referenced a node or field that produced no output. Suggestion from evidence: run the Health Analyzer; it lists broken references as VERIFIED problems.");
    if (/Invalid JSON/i.test(err)) hints.push("The upstream output was not valid JSON. Suggestion from evidence: check the resolved inputs above; in simulation, set simulated_response or simulated_body on the upstream node.");
    if (/Blocked/i.test(err)) hints.push("The SSRF guard blocked this URL. Suggestion from evidence: enable 'Allow local network targets' for the run only if the target is a service you control.");
    if (/Provider returned HTTP/i.test(err)) hints.push("The provider rejected the request. Suggestion from evidence: verify the base URL, model name, and that the env var named in api_key_env is set.");
    if (!hints.length) hints.push("Suggestion from evidence: compare the resolved inputs above with the node configuration; the error text is the provider/engine message verbatim.");
  }
  if (ex.attempt > 1) hints.push(`This node needed ${ex.attempt} attempts. Suggestion from evidence: if this recurs, look at retries and timeout settings rather than re-running blindly.`);
  return hints;
}
function renderRunDetail(run) {
  const box = $("#run-detail");
  box.classList.remove("hidden");
  const execs = run.node_executions || [];
  box.innerHTML =
    `<h2>Run ${esc(run.id.slice(0, 8))} ${run.simulation ? '<span class="sim-tag">SIMULATED</span>' : ""}</h2>
     <div class="kv">
       <div class="cell"><div class="k">Status</div><div class="v">${esc(run.status)}</div></div>
       <div class="cell"><div class="k">Duration</div><div class="v">${fmtMs(run.duration_ms)}</div></div>
       <div class="cell"><div class="k">Tokens (measured)</div><div class="v">${run.total_tokens || 0}</div></div>
       <div class="cell"><div class="k">Cost (measured)</div><div class="v">${fmt$(run.total_cost)}</div></div>
     </div>
     ${run.error ? `<p class="msg error">${esc(run.error)}</p>` : ""}
     ${run.status === "waiting_approval" ? `<p class="msg">This run is paused at a human approval node. Decide it in the Approvals tab.</p>` : ""}
     ${["running", "queued", "waiting_approval"].includes(run.status) ? `<button class="btn btn-danger" id="run-cancel">Cancel run</button>` : ""}
     <h3>Node executions (debugger)</h3>
     <div id="exec-list"></div>
     <div id="exec-detail"></div>
     <h3>Final output</h3>
     <pre class="dump">${esc(dump(run.final_output))}</pre>`;
  const cancelBtn = $("#run-cancel");
  if (cancelBtn) cancelBtn.addEventListener("click", async () => {
    try { await api(`/api/runs/${run.id}/cancel`, { method: "POST" }); } catch (err) { alert(err.message); }
  });
  const list = box.querySelector("#exec-list");
  for (const ex of execs) {
    const row = document.createElement("div");
    row.className = "exec-row";
    row.innerHTML = `<strong>${esc(ex.node_name || ex.node_id)}</strong> <span class="pill ${esc(ex.status)}">${esc(ex.status)}</span>
      ${run.simulation ? '<span class="sim-tag">SIMULATED</span>' : ""}
      <div class="meta">${esc(ex.node_type)} &middot; attempt ${ex.attempt} &middot; ${fmtMs(ex.duration_ms)} &middot; tokens ${ex.tokens_total || 0} &middot; cost ${fmt$(ex.cost)}${ex.branch_taken ? " &middot; branch: " + esc(ex.branch_taken) : ""}</div>
      ${ex.error ? `<div class="meta" style="color:var(--danger)">${esc(ex.error)}</div>` : ""}`;
    row.addEventListener("click", () => {
      const d = box.querySelector("#exec-detail");
      const hints = hintsFor(ex);
      d.innerHTML =
        `<h3>${esc(ex.node_name || ex.node_id)} detail</h3>
         <p class="hint">Resolved inputs</p><pre class="dump">${esc(dump(ex.inputs))}</pre>
         <p class="hint">Outputs</p><pre class="dump">${esc(dump(ex.outputs))}</pre>
         ${ex.error ? `<p class="hint">Error</p><pre class="dump">${esc(ex.error)}</pre>` : ""}
         ${hints.length ? `<p class="hint">Troubleshooting</p>` + hints.map((h) => `<div class="finding advisory"><span class="lvl">Suggestion</span><br>${esc(h)}</div>`).join("") : ""}`;
    });
    list.appendChild(row);
  }
}

/* ------------------------------------------------------------ approvals */
async function refreshApprovalBadge() {
  try {
    const pending = await api("/api/approvals?status=pending");
    const badge = $("#approval-badge");
    badge.textContent = pending.length;
    badge.classList.toggle("hidden", !pending.length);
  } catch (err) { /* badge is best-effort */ }
}
async function loadApprovals() {
  const box = $("#approval-list");
  try {
    const items = await api("/api/approvals");
    if (!items.length) { box.innerHTML = `<p class="hint">No approvals recorded yet. Run the email drafting template in simulation to see one.</p>`; return; }
    box.innerHTML = "";
    for (const a of items) {
      const card = document.createElement("div");
      card.className = "card";
      card.style.marginBottom = "10px";
      card.innerHTML = `<h4>${esc(a.node_name || a.node_id)} <span class="pill ${a.status === "pending" ? "waiting_approval" : a.status === "approved" ? "succeeded" : "failed"}">${esc(a.status)}</span></h4>
        <p>${esc(a.message || "")}</p>
        <p class="hint">Run ${esc(a.run_id.slice(0, 8))} &middot; requested ${esc(fmtTs(a.created_at))} &middot; expires ${esc(fmtTs(a.expires_at))}</p>
        <p class="hint">Payload to approve:</p>
        <pre class="dump">${esc(dump(a.payload))}</pre>
        ${a.decided_at ? `<p class="hint">Decided by ${esc(a.decided_by || "")} at ${esc(a.decided_at)}</p>` : ""}`;
      if (a.status === "pending") {
        const ok = document.createElement("button");
        ok.className = "btn btn-accent"; ok.textContent = "Approve";
        const no = document.createElement("button");
        no.className = "btn btn-danger"; no.textContent = "Reject";
        const decide = async (decision) => {
          try {
            await api(`/api/approvals/${a.id}/decide`, {
              method: "POST",
              headers: { "X-Admin-Token": $("#admin-token").value },
              body: JSON.stringify({ decision }),
            });
            loadApprovals(); refreshApprovalBadge();
          } catch (err) { alert(err.message); }
        };
        ok.addEventListener("click", () => decide("approved"));
        no.addEventListener("click", () => decide("rejected"));
        card.append(ok, " ", no);
      }
      box.appendChild(card);
    }
  } catch (err) { box.innerHTML = `<p class="msg error">${esc(err.message)}</p>`; }
}

/* ------------------------------------------------------------ chrome/init */
const themeBtn = $("#theme-toggle");
function setTheme(t) { document.documentElement.dataset.theme = t; localStorage.setItem("ff-theme", t); }
themeBtn.addEventListener("click", () =>
  setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark"));
setTheme(localStorage.getItem("ff-theme") || "dark");

if (window.BELLOWSFLOW_DEMO_TOKEN) $("#admin-token").value = window.BELLOWSFLOW_DEMO_TOKEN;

buildPalette();
loadDefinition(freshDefinition(), "", null);
refreshApprovalBadge();
setInterval(refreshApprovalBadge, 10000);
