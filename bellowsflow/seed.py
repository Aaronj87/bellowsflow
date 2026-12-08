"""Demo seeding: loads the bundled template workflows from templates_data/
into the database (marked as templates) plus one deliberately broken demo
workflow (a normal workflow) for the Health Analyzer and Debugger.
Idempotent: existing workflows with the same name are skipped.
"""
import json
import os

from . import db

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "templates_data")


def load_template_files():
    out = []
    if not os.path.isdir(DATA_DIR):
        return out
    for fname in sorted(os.listdir(DATA_DIR)):
        if not fname.endswith(".json"):
            continue
        with open(os.path.join(DATA_DIR, fname)) as f:
            data = json.load(f)
        data["_file"] = fname
        out.append(data)
    return out


def template_definitions():
    """All bundled templates (excluding the broken demo workflow)."""
    return [t for t in load_template_files() if t["_file"] != "demo_broken.json"]


def seed_demo():
    created_templates = []
    created_workflows = []
    for entry in load_template_files():
        if db.workflow_name_exists(entry["name"]):
            continue
        is_broken_demo = entry["_file"] == "demo_broken.json"
        db.create_workflow(entry["name"], entry.get("description", ""),
                           entry["workflow"], is_template=0 if is_broken_demo else 1)
        if is_broken_demo:
            created_workflows.append(entry["name"])
        else:
            created_templates.append(entry["name"])
    return {"templates_created": created_templates,
            "workflows_created": created_workflows}
