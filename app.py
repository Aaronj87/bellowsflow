#!/usr/bin/env python3
"""BellowsFlow - visual workflow automation for
AI-powered business processes.

Run:  ./run.sh   or   python app.py
Env:  BELLOWSFLOW_PORT (default 5860), BELLOWSFLOW_DB (SQLite path),
      BELLOWSFLOW_ADMIN_TOKEN (required for approval decisions; when unset,
      a clearly labeled local demo token is used - see SECURITY.md).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from flask import Flask, jsonify, render_template, request

from bellowsflow import assistant as assistant_mod
from bellowsflow import db, estimator, health, seed
from bellowsflow.engine import Engine
from bellowsflow.schema import NODE_TYPES, validate_workflow

app = Flask(__name__)
engine = Engine()

DEMO_ADMIN_TOKEN = "demo-admin-token"


def admin_token():
    return os.environ.get("BELLOWSFLOW_ADMIN_TOKEN") or DEMO_ADMIN_TOKEN


def require_admin():
    token = request.headers.get("X-Admin-Token", "")
    if token != admin_token():
        return jsonify({"error": "A valid admin token is required for this "
                                 "action (X-Admin-Token header)."}), 401
    return None


@app.before_request
def _ensure_db():
    db.init_db()


# --------------------------------------------------------------------- UI

@app.route("/")
def index():
    return render_template(
        "index.html",
        demo_token=DEMO_ADMIN_TOKEN if not os.environ.get("BELLOWSFLOW_ADMIN_TOKEN") else "",
    )


@app.route("/api/meta")
def meta():
    return jsonify({
        "node_types": NODE_TYPES,
        "admin_token_is_demo": not bool(os.environ.get("BELLOWSFLOW_ADMIN_TOKEN")),
    })


# --------------------------------------------------------------- workflows

@app.route("/api/workflows", methods=["GET"])
def list_workflows():
    return jsonify(db.list_workflows())


@app.route("/api/workflows", methods=["POST"])
def create_workflow():
    data = request.get_json(force=True)
    definition = data.get("definition") or {}
    errors = validate_workflow(definition)
    if errors:
        return jsonify({"error": "Invalid workflow: " + " ".join(errors)}), 400
    wf = db.create_workflow(data.get("name", "Untitled workflow"),
                            data.get("description", ""), definition)
    return jsonify(wf), 201


@app.route("/api/workflows/<wid>", methods=["GET"])
def get_workflow(wid):
    wf = db.get_workflow(wid)
    if not wf:
        return jsonify({"error": "Workflow not found."}), 404
    return jsonify(wf)


@app.route("/api/workflows/<wid>", methods=["PUT"])
def update_workflow(wid):
    data = request.get_json(force=True)
    definition = data.get("definition") or {}
    errors = validate_workflow(definition)
    if errors:
        return jsonify({"error": "Invalid workflow: " + " ".join(errors)}), 400
    if not db.update_workflow(wid, data.get("name", "Untitled workflow"),
                              data.get("description", ""), definition):
        return jsonify({"error": "Workflow not found."}), 404
    return jsonify(db.get_workflow(wid))


@app.route("/api/workflows/<wid>", methods=["DELETE"])
def delete_workflow(wid):
    if not db.delete_workflow(wid):
        return jsonify({"error": "Workflow not found."}), 404
    return jsonify({"deleted": True})


@app.route("/api/workflows/<wid>/duplicate", methods=["POST"])
def duplicate_workflow(wid):
    wf = db.get_workflow(wid)
    if not wf:
        return jsonify({"error": "Workflow not found."}), 404
    copy = db.create_workflow(wf["name"] + " (copy)", wf["description"],
                              wf["definition"])
    return jsonify(copy), 201


@app.route("/api/workflows/import", methods=["POST"])
def import_workflow():
    data = request.get_json(force=True)
    definition = data.get("definition") or data
    errors = validate_workflow(definition)
    if errors:
        return jsonify({"error": "Import rejected: " + " ".join(errors)}), 400
    wf = db.create_workflow(data.get("name") or definition.get("name")
                            or "Imported workflow",
                            data.get("description", ""), definition)
    return jsonify(wf), 201


@app.route("/api/workflows/<wid>/export")
def export_workflow(wid):
    wf = db.get_workflow(wid)
    if not wf:
        return jsonify({"error": "Workflow not found."}), 404
    payload = {"name": wf["name"], "description": wf["description"],
               "definition": wf["definition"]}
    return jsonify(payload)


@app.route("/api/health", methods=["POST"])
def health_adhoc():
    data = request.get_json(force=True)
    return jsonify(health.analyze(data.get("definition") or {}))


@app.route("/api/workflows/<wid>/health", methods=["POST"])
def workflow_health(wid):
    wf = db.get_workflow(wid)
    if not wf:
        return jsonify({"error": "Workflow not found."}), 404
    definition = (request.get_json(silent=True) or {}).get("definition") \
        or wf["definition"]
    return jsonify(health.analyze(definition))


@app.route("/api/workflows/<wid>/estimate")
def workflow_estimate(wid):
    wf = db.get_workflow(wid)
    if not wf:
        return jsonify({"error": "Workflow not found."}), 404
    runs_per_day = request.args.get("runs_per_day", default=1, type=int)
    return jsonify({
        "estimated": estimator.estimate(wf["definition"], runs_per_day),
        "measured": estimator.measured(wid),
    })


# --------------------------------------------------------------------- runs

@app.route("/api/workflows/<wid>/runs", methods=["POST"])
def start_run(wid):
    wf = db.get_workflow(wid)
    if not wf:
        return jsonify({"error": "Workflow not found."}), 404
    data = request.get_json(silent=True) or {}
    run = engine.start_run(
        wf,
        simulation=bool(data.get("simulation", True)),
        allow_local_network=bool(data.get("allow_local_network", False)),
        inputs=data.get("inputs") or {},
    )
    return jsonify(run), 201


@app.route("/api/runs", methods=["GET"])
def list_runs():
    return jsonify(db.list_runs(workflow_id=request.args.get("workflow_id")))


@app.route("/api/runs/<rid>", methods=["GET"])
def get_run(rid):
    run = db.get_run(rid)
    if not run:
        return jsonify({"error": "Run not found."}), 404
    run["node_executions"] = db.list_node_executions(rid)
    approval = db.pending_approval_for_run(rid)
    run["pending_approval"] = approval
    return jsonify(run)


@app.route("/api/runs/<rid>/cancel", methods=["POST"])
def cancel_run(rid):
    run = db.get_run(rid)
    if not run:
        return jsonify({"error": "Run not found."}), 404
    if run["status"] in ("succeeded", "failed", "cancelled"):
        return jsonify({"error": f"Run is already {run['status']} and cannot "
                                 "be cancelled."}), 409
    if not engine.cancel(rid):
        return jsonify({"error": "Run is not active in this process."}), 409
    return jsonify({"cancelling": True})


@app.route("/api/runs/<rid>/export")
def export_run(rid):
    run = db.get_run(rid)
    if not run:
        return jsonify({"error": "Run not found."}), 404
    run["node_executions"] = db.list_node_executions(rid)
    return jsonify(run)


# ---------------------------------------------------------------- approvals

@app.route("/api/approvals", methods=["GET"])
def list_approvals():
    return jsonify(db.list_approvals(status=request.args.get("status")))


@app.route("/api/approvals/<aid>/decide", methods=["POST"])
def decide_approval(aid):
    denied = require_admin()
    if denied:
        return denied
    data = request.get_json(force=True)
    decision = data.get("decision")
    if decision not in ("approved", "rejected"):
        return jsonify({"error": "decision must be 'approved' or 'rejected'."}), 400
    approval = db.get_approval(aid)
    if not approval:
        return jsonify({"error": "Approval not found."}), 404
    run = db.get_run(approval["run_id"])
    if run and run["status"] in ("succeeded", "failed", "cancelled"):
        return jsonify({"error": "This run has already finished; its "
                                 "approvals can no longer be decided."}), 409
    decided = db.decide_approval(aid, decision,
                                 data.get("decided_by") or "local admin")
    if decided is None:
        return jsonify({"error": "Approval is no longer pending (already "
                                 "decided or expired)."}), 409
    engine.notify_approval(approval["run_id"])
    return jsonify(decided)


# ---------------------------------------------------------------- assistant

@app.route("/api/assistant/generate", methods=["POST"])
def assistant_generate():
    data = request.get_json(force=True)
    description = (data.get("description") or "").strip()
    if not description:
        return jsonify({"error": "Describe the process you want to automate."}), 400
    provider = data.get("provider") or {}
    if provider.get("base_url"):
        try:
            definition, meta = assistant_mod.generate(description, provider)
        except Exception as exc:
            return jsonify({"error": f"Assistant failed: {exc}"}), 502
        return jsonify({"definition": definition, **meta})
    templates = seed.template_definitions()
    names = [t["name"] for t in templates]
    match = assistant_mod.canned_demo_match(description, names)
    if match:
        entry = next(t for t in templates if t["name"] == match)
        return jsonify({
            "definition": entry["workflow"],
            "canned_demo": True,
            "note": "No AI provider is configured, so this is a canned demo: "
                    f"your description matched the bundled template '{match}'. "
                    "It is loaded as an unsaved draft for review.",
        })
    return jsonify({
        "error": "No AI provider is configured for the assistant. Add a "
                 "provider base URL and model to generate a workflow from "
                 "text, or start from the template gallery instead.",
        "templates_available": names,
    }), 400


# ---------------------------------------------------------------------- demo

@app.route("/api/demo/seed", methods=["POST"])
def demo_seed():
    return jsonify(seed.seed_demo())


@app.route("/api/templates", methods=["GET"])
def list_templates():
    return jsonify([
        {"name": t["name"], "description": t.get("description", ""),
         "definition": t["workflow"]}
        for t in seed.template_definitions()
    ])


if __name__ == "__main__":
    db.init_db()
    port = int(os.environ.get("BELLOWSFLOW_PORT", "5860"))
    print(f"BellowsFlow on http://127.0.0.1:{port}")
    if not os.environ.get("BELLOWSFLOW_ADMIN_TOKEN"):
        print(f"BELLOWSFLOW_ADMIN_TOKEN is not set; approval actions use the "
              f"local demo token '{DEMO_ADMIN_TOKEN}' (local demo only).")
    app.run(host="127.0.0.1", port=port, threaded=True)
