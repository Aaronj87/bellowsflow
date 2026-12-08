"""SQLite storage for BellowsFlow.

One database file holds workflows, runs, node executions, and approvals.
All payloads are stored as JSON text. Nothing secret is ever stored here:
AI node configs reference API keys by environment variable *name* only.
"""
import json
import os
import sqlite3
import threading
import time
import uuid

_lock = threading.Lock()


def db_path():
    return os.environ.get(
        "BELLOWSFLOW_DB",
        os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "bellowsflow.db"),
    )


def connect():
    conn = sqlite3.connect(db_path(), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db():
    with _lock, connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS workflows (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                description TEXT DEFAULT '',
                definition TEXT NOT NULL,
                is_template INTEGER DEFAULT 0,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS runs (
                id TEXT PRIMARY KEY,
                workflow_id TEXT NOT NULL,
                workflow_name TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'queued',
                simulation INTEGER NOT NULL DEFAULT 0,
                allow_local_network INTEGER NOT NULL DEFAULT 0,
                inputs TEXT DEFAULT '{}',
                final_output TEXT,
                error TEXT,
                total_tokens INTEGER DEFAULT 0,
                total_cost REAL DEFAULT 0,
                started_at REAL,
                finished_at REAL,
                created_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS node_executions (
                id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL,
                node_id TEXT NOT NULL,
                node_type TEXT NOT NULL,
                node_name TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'pending',
                inputs TEXT,
                outputs TEXT,
                error TEXT,
                branch TEXT,
                attempt INTEGER DEFAULT 1,
                duration_ms REAL,
                tokens_in INTEGER DEFAULT 0,
                tokens_out INTEGER DEFAULT 0,
                cost REAL DEFAULT 0,
                started_at REAL,
                finished_at REAL
            );
            CREATE TABLE IF NOT EXISTS approvals (
                id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL,
                node_id TEXT NOT NULL,
                node_name TEXT DEFAULT '',
                message TEXT DEFAULT '',
                payload TEXT,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at REAL NOT NULL,
                expires_at REAL NOT NULL,
                decided_at REAL,
                decided_by TEXT
            );
            """
        )


def new_id(prefix=""):
    return prefix + uuid.uuid4().hex[:16]


def now():
    return time.time()


# ---------------------------------------------------------------- workflows

def create_workflow(name, description, definition, is_template=0):
    wid = new_id("wf_")
    t = now()
    with _lock, connect() as conn:
        conn.execute(
            "INSERT INTO workflows (id, name, description, definition, is_template,"
            " created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
            (wid, name, description, json.dumps(definition), is_template, t, t),
        )
    return get_workflow(wid)


def get_workflow(wid):
    with connect() as conn:
        row = conn.execute("SELECT * FROM workflows WHERE id=?", (wid,)).fetchone()
    if row is None:
        return None
    d = dict(row)
    d["definition"] = json.loads(d["definition"])
    d["is_template"] = bool(d["is_template"])
    return d


def list_workflows(include_templates=True):
    q = "SELECT * FROM workflows"
    if not include_templates:
        q += " WHERE is_template=0"
    q += " ORDER BY is_template DESC, updated_at DESC"
    with connect() as conn:
        rows = conn.execute(q).fetchall()
    out = []
    for row in rows:
        d = dict(row)
        d["definition"] = json.loads(d["definition"])
        d["is_template"] = bool(d["is_template"])
        out.append(d)
    return out


def update_workflow(wid, name, description, definition):
    with _lock, connect() as conn:
        cur = conn.execute(
            "UPDATE workflows SET name=?, description=?, definition=?, updated_at=?"
            " WHERE id=?",
            (name, description, json.dumps(definition), now(), wid),
        )
    return cur.rowcount > 0


def delete_workflow(wid):
    with _lock, connect() as conn:
        cur = conn.execute("DELETE FROM workflows WHERE id=?", (wid,))
    return cur.rowcount > 0


def workflow_name_exists(name):
    with connect() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS c FROM workflows WHERE name=?", (name,)
        ).fetchone()
    return row["c"] > 0


# --------------------------------------------------------------------- runs

def create_run(workflow, simulation, allow_local_network, inputs):
    rid = new_id("run_")
    with _lock, connect() as conn:
        conn.execute(
            "INSERT INTO runs (id, workflow_id, workflow_name, status, simulation,"
            " allow_local_network, inputs, created_at) VALUES (?,?,?,?,?,?,?,?)",
            (rid, workflow["id"], workflow["name"], "queued",
             1 if simulation else 0, 1 if allow_local_network else 0,
             json.dumps(inputs or {}), now()),
        )
    return get_run(rid)


def get_run(rid):
    with connect() as conn:
        row = conn.execute("SELECT * FROM runs WHERE id=?", (rid,)).fetchone()
    if row is None:
        return None
    d = dict(row)
    d["inputs"] = json.loads(d["inputs"] or "{}")
    d["simulation"] = bool(d["simulation"])
    d["allow_local_network"] = bool(d["allow_local_network"])
    if d["final_output"]:
        try:
            d["final_output"] = json.loads(d["final_output"])
        except (TypeError, ValueError):
            pass
    d["duration_ms"] = _duration_ms(d)
    return d


def _duration_ms(d):
    if d.get("started_at") and d.get("finished_at"):
        return (d["finished_at"] - d["started_at"]) * 1000.0
    return None


def list_runs(workflow_id=None, limit=100):
    q = "SELECT * FROM runs"
    args = []
    if workflow_id:
        q += " WHERE workflow_id=?"
        args.append(workflow_id)
    q += " ORDER BY created_at DESC LIMIT ?"
    args.append(limit)
    with connect() as conn:
        rows = conn.execute(q, args).fetchall()
    out = []
    for row in rows:
        d = dict(row)
        d["inputs"] = json.loads(d["inputs"] or "{}")
        d["simulation"] = bool(d["simulation"])
        d["allow_local_network"] = bool(d["allow_local_network"])
        if d.get("final_output"):
            try:
                d["final_output"] = json.loads(d["final_output"])
            except (TypeError, ValueError):
                pass
        d["duration_ms"] = _duration_ms(d)
        out.append(d)
    return out


def update_run(rid, **fields):
    if not fields:
        return
    for key in ("inputs", "final_output"):
        if key in fields and fields[key] is not None \
                and not isinstance(fields[key], str):
            fields[key] = json.dumps(fields[key], default=str)
    cols = ", ".join(f"{k}=?" for k in fields)
    with _lock, connect() as conn:
        conn.execute(f"UPDATE runs SET {cols} WHERE id=?",
                     (*fields.values(), rid))


# ----------------------------------------------------------- node executions

def create_node_execution(run_id, node):
    eid = new_id("ex_")
    with _lock, connect() as conn:
        conn.execute(
            "INSERT INTO node_executions (id, run_id, node_id, node_type, node_name,"
            " status) VALUES (?,?,?,?,?, 'pending')",
            (eid, run_id, node["id"], node["type"], node.get("name", node["id"])),
        )
    return eid


def update_node_execution(eid, **fields):
    if "inputs" in fields and not isinstance(fields["inputs"], str):
        fields["inputs"] = json.dumps(fields["inputs"], default=str)
    if "outputs" in fields and not isinstance(fields["outputs"], str):
        fields["outputs"] = json.dumps(fields["outputs"], default=str)
    cols = ", ".join(f"{k}=?" for k in fields)
    with _lock, connect() as conn:
        conn.execute(f"UPDATE node_executions SET {cols} WHERE id=?",
                     (*fields.values(), eid))


def list_node_executions(run_id):
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM node_executions WHERE run_id=? ORDER BY started_at IS NULL,"
            " started_at, rowid", (run_id,)
        ).fetchall()
    out = []
    for row in rows:
        d = dict(row)
        for key in ("inputs", "outputs"):
            if d[key]:
                try:
                    d[key] = json.loads(d[key])
                except (TypeError, ValueError):
                    pass
        d["tokens_total"] = (d.get("tokens_in") or 0) + (d.get("tokens_out") or 0)
        d["branch_taken"] = d.get("branch")
        out.append(d)
    return out


# ----------------------------------------------------------------- approvals

def create_approval(run_id, node, message, payload, ttl_seconds):
    aid = new_id("ap_")
    t = now()
    with _lock, connect() as conn:
        conn.execute(
            "INSERT INTO approvals (id, run_id, node_id, node_name, message, payload,"
            " status, created_at, expires_at) VALUES (?,?,?,?,?,?, 'pending', ?, ?)",
            (aid, run_id, node["id"], node.get("name", node["id"]), message,
             json.dumps(payload, default=str), t, t + max(1, ttl_seconds)),
        )
    return get_approval(aid)


def get_approval(aid):
    with connect() as conn:
        row = conn.execute("SELECT * FROM approvals WHERE id=?", (aid,)).fetchone()
    if row is None:
        return None
    d = dict(row)
    if d["payload"]:
        try:
            d["payload"] = json.loads(d["payload"])
        except (TypeError, ValueError):
            pass
    return d


def pending_approval_for_run(run_id):
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM approvals WHERE run_id=? AND status='pending'"
            " ORDER BY created_at LIMIT 1", (run_id,)
        ).fetchone()
    if row is None:
        return None
    d = dict(row)
    if d["payload"]:
        try:
            d["payload"] = json.loads(d["payload"])
        except (TypeError, ValueError):
            pass
    return d


def list_approvals(status=None):
    q = "SELECT * FROM approvals"
    args = []
    if status:
        q += " WHERE status=?"
        args.append(status)
    q += " ORDER BY created_at DESC LIMIT 200"
    with connect() as conn:
        rows = conn.execute(q, args).fetchall()
    out = []
    for row in rows:
        d = dict(row)
        if d["payload"]:
            try:
                d["payload"] = json.loads(d["payload"])
            except (TypeError, ValueError):
                pass
        out.append(d)
    return out


def decide_approval(aid, decision, decided_by):
    """Atomically move a pending approval to approved/rejected.

    Returns the approval row on success, None if it was not pending
    (already decided or expired). This is the duplicate-execution guard:
    a second decision attempt on the same approval always fails.
    """
    with _lock, connect() as conn:
        cur = conn.execute(
            "UPDATE approvals SET status=?, decided_at=?, decided_by=?"
            " WHERE id=? AND status='pending'",
            (decision, now(), decided_by, aid),
        )
        if cur.rowcount == 0:
            return None
    return get_approval(aid)


def expire_approval(aid):
    with _lock, connect() as conn:
        conn.execute(
            "UPDATE approvals SET status='expired', decided_at=?"
            " WHERE id=? AND status='pending'",
            (now(), aid),
        )
