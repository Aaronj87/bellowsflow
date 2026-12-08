"""Workflow Cost Estimator.

ESTIMATED costs come from AI node configs: configured price per 1M tokens
times the node's expected token counts, times a user-supplied run volume.
MEASURED costs come from real (non-simulation) run history in the
database. The two are always reported separately and never blended.
"""
from . import db
from .nodes import compute_cost


def estimate(definition, runs_per_day=1):
    per_run = 0.0
    breakdown = []
    for node in definition.get("nodes", []):
        if node["type"] != "ai_model":
            continue
        cfg = node.get("config", {}) or {}
        cost = compute_cost(int(cfg.get("est_input_tokens", 0) or 0),
                            int(cfg.get("est_output_tokens", 0) or 0),
                            float(cfg.get("price_input_per_1m", 0) or 0),
                            float(cfg.get("price_output_per_1m", 0) or 0))
        per_run += cost
        breakdown.append({"node_id": node["id"],
                          "node_name": node.get("name", node["id"]),
                          "cost_per_run": round(cost, 6)})
    return {
        "label": "ESTIMATED",
        "cost_per_run": round(per_run, 6),
        "runs_per_day": runs_per_day,
        "cost_per_day": round(per_run * runs_per_day, 4),
        "cost_per_month": round(per_run * runs_per_day * 30, 2),
        "breakdown": breakdown,
    }


def measured(workflow_id):
    runs = [r for r in db.list_runs(workflow_id=workflow_id, limit=500)
            if not r["simulation"] and r["status"] in ("succeeded", "failed")]
    if not runs:
        return {"label": "MEASURED", "runs_counted": 0,
                "average_cost_per_run": None,
                "note": "No real (non-simulation) runs recorded yet."}
    avg = sum(r["total_cost"] for r in runs) / len(runs)
    return {"label": "MEASURED", "runs_counted": len(runs),
            "average_cost_per_run": round(avg, 6),
            "note": "Average of actual recorded costs from real runs."}
