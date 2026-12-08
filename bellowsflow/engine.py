"""The BellowsFlow execution engine.

Runs execute on a background thread so the API can report progress, a run
can pause at a human_approval node, and a running run can be cancelled.

Execution model:
- The graph is validated first (structure + acyclic). Invalid workflows
  fail the run immediately with the validation errors recorded.
- Nodes run in topological order. An edge becomes "active" when its
  source node succeeds; a condition node activates only its chosen
  branch port. A node runs only if it is a trigger or has at least one
  active incoming edge; otherwise it is recorded as "skipped".
- A node's primary input is the output of its first executed
  predecessor; configs pull exact values with {{node.output.field}}
  template references.
- Node failures honor the node's retries and on_error config
  ("stop" fails the run, "continue" records the failure and carries on
  with a null output).
- Runs are one-shot: a run is created fresh by the API, executes once,
  and can never be resumed or re-executed. Approvals can be decided
  exactly once (enforced atomically in the database).
"""
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout

from . import db
from .nodes import EXECUTORS, ApprovalRequired, NodeError
from .schema import find_cycle, topo_order, validate_workflow


class CancelledError(Exception):
    pass


class Engine:
    def __init__(self):
        self._live = {}  # run_id -> {"cancel": Event, "approval": Event}
        self._lock = threading.Lock()

    # ------------------------------------------------------------- public

    def start_run(self, workflow, simulation=False, allow_local_network=False,
                  inputs=None):
        run = db.create_run(workflow, simulation, allow_local_network, inputs or {})
        live = {"cancel": threading.Event(), "approval": threading.Event()}
        with self._lock:
            self._live[run["id"]] = live
        thread = threading.Thread(
            target=self._execute, args=(workflow, run["id"], live), daemon=True)
        thread.start()
        return db.get_run(run["id"])

    def cancel(self, run_id):
        with self._lock:
            live = self._live.get(run_id)
        if live is None:
            return False
        live["cancel"].set()
        live["approval"].set()  # wake a paused approval wait so it can cancel
        return True

    def notify_approval(self, run_id):
        with self._lock:
            live = self._live.get(run_id)
        if live is not None:
            live["approval"].set()

    def is_live(self, run_id):
        with self._lock:
            return run_id in self._live

    # ------------------------------------------------------------ internal

    def _sleep(self, live, seconds):
        end = time.time() + seconds
        while time.time() < end:
            if live["cancel"].is_set():
                raise CancelledError("Run was cancelled.")
            time.sleep(min(0.05, max(0.0, end - time.time())))

    def _execute(self, workflow, run_id, live):
        definition = workflow["definition"]
        started = time.time()
        db.update_run(run_id, status="running", started_at=started)
        try:
            errors = validate_workflow(definition)
            if errors:
                raise NodeError("Workflow validation failed: " + " ".join(errors))
            if find_cycle(definition):
                raise NodeError("Workflow graph contains a cycle; cycles are not supported.")
            order = topo_order(definition)
            nodes = {n["id"]: n for n in definition["nodes"]}
            exec_ids = {nid: db.create_node_execution(run_id, nodes[nid])
                        for nid in order}
            settings = definition.get("settings", {}) or {}
            workflow_timeout = float(settings.get("timeout_seconds", 0) or 0)

            outputs = {}
            active_edges = set()  # (from_node, from_port)
            executed = set()
            last_output = None

            for nid in order:
                if live["cancel"].is_set():
                    self._skip_remaining(run_id, exec_ids, outputs, order, nid)
                    db.update_run(run_id, status="cancelled",
                                  finished_at=time.time(),
                                  error="Run cancelled by user.")
                    return
                if workflow_timeout and time.time() - started > workflow_timeout:
                    self._skip_remaining(run_id, exec_ids, outputs, order, nid)
                    db.update_run(run_id, status="failed", finished_at=time.time(),
                                  error=f"Workflow timed out after {workflow_timeout}s.")
                    return
                node = nodes[nid]
                incoming = [e for e in definition["edges"] if e["to_node"] == nid]
                is_trigger = node["type"] == "manual_trigger"
                active_in = [e for e in incoming
                             if (e["from_node"], e.get("from_port", "out")) in active_edges]
                if not is_trigger and not active_in:
                    db.update_node_execution(exec_ids[nid], status="skipped",
                                             started_at=time.time(),
                                             finished_at=time.time(), duration_ms=0)
                    continue
                primary = None
                for e in incoming:
                    if e["from_node"] in outputs:
                        primary = outputs[e["from_node"]]
                        break
                ctx = {
                    "outputs": dict(outputs),
                    "inputs": db.get_run(run_id)["inputs"],
                    "simulation": bool(db.get_run(run_id)["simulation"]),
                    "allow_local_network": bool(
                        db.get_run(run_id)["allow_local_network"]),
                    "primary_input": primary,
                    "sleep": lambda s: self._sleep(live, s),
                }
                result = self._run_node(run_id, exec_ids[nid], node, ctx, live)
                if result["status"] == "cancelled":
                    self._skip_remaining(run_id, exec_ids, outputs, order, nid,
                                         include_current=False)
                    db.update_run(run_id, status="cancelled",
                                  finished_at=time.time(),
                                  error="Run cancelled by user.")
                    return
                if result["status"] == "failed":
                    self._skip_remaining(run_id, exec_ids, outputs, order, nid,
                                         include_current=False)
                    db.update_run(run_id, status="failed", finished_at=time.time(),
                                  error=result["error"])
                    return
                outputs[nid] = result["output"]
                executed.add(nid)
                last_output = result["output"]
                branch = result.get("branch")
                for e in definition["edges"]:
                    if e["from_node"] != nid:
                        continue
                    port = e.get("from_port", "out")
                    if node["type"] == "condition" and branch and port != branch:
                        continue
                    active_edges.add((nid, port))

            totals = self._totals(run_id)
            end_nodes = [n for n in definition["nodes"] if n["type"] == "end"]
            final = last_output
            if end_nodes and end_nodes[0]["id"] in outputs:
                final = outputs[end_nodes[0]["id"]]
            db.update_run(run_id, status="succeeded", finished_at=time.time(),
                          final_output=_jsonable(final), **totals)
        except NodeError as exc:
            db.update_run(run_id, status="failed", finished_at=time.time(),
                          error=str(exc), **self._totals(run_id))
        except Exception as exc:  # engine must never die silently
            db.update_run(run_id, status="failed", finished_at=time.time(),
                          error=f"Engine error: {exc}", **self._totals(run_id))
        finally:
            with self._lock:
                self._live.pop(run_id, None)

    def _skip_remaining(self, run_id, exec_ids, outputs, order, from_nid,
                        include_current=True):
        seen_current = False
        for nid in order:
            if nid == from_nid:
                seen_current = True
                if not include_current:
                    continue
            if seen_current and nid not in outputs:
                row = [e for e in db.list_node_executions(run_id)
                       if e["node_id"] == nid]
                if row and row[0]["status"] in ("pending",):
                    db.update_node_execution(exec_ids[nid], status="skipped",
                                             started_at=time.time(),
                                             finished_at=time.time(), duration_ms=0)

    def _totals(self, run_id):
        execs = db.list_node_executions(run_id)
        return {
            "total_tokens": sum(e["tokens_in"] + e["tokens_out"] for e in execs),
            "total_cost": round(sum(e["cost"] for e in execs), 8),
        }

    def _run_node(self, run_id, exec_id, node, ctx, live):
        """Execute one node with retries, timeout, and approval handling."""
        cfg = node.get("config", {}) or {}
        retries = int(cfg.get("retries", 0) or 0)
        timeout = float(cfg.get("timeout_seconds", 60) or 60)
        on_error = cfg.get("on_error", "stop")
        executor = EXECUTORS[node["type"]]
        attempt = 0
        while True:
            attempt += 1
            t0 = time.time()
            db.update_node_execution(exec_id, status="running", attempt=attempt,
                                     started_at=t0, error=None)
            pool = ThreadPoolExecutor(max_workers=1)
            try:
                future = pool.submit(executor, node, ctx)
                output, meta = future.result(timeout=timeout)
                duration = (time.time() - t0) * 1000
                db.update_node_execution(
                    exec_id, status="succeeded", outputs=output,
                    inputs=meta.get("inputs"), branch=meta.get("branch"),
                    tokens_in=meta.get("tokens_in", 0),
                    tokens_out=meta.get("tokens_out", 0),
                    cost=meta.get("cost", 0), duration_ms=duration,
                    finished_at=time.time())
                return {"status": "succeeded", "output": output,
                        "branch": meta.get("branch")}
            except ApprovalRequired as ap:
                pool.shutdown(wait=False)
                return self._handle_approval(run_id, exec_id, node, ap, live, t0)
            except FutureTimeout:
                pool.shutdown(wait=False)
                err = f"Node timed out after {timeout}s."
                db.update_node_execution(exec_id, status="failed", error=err,
                                         duration_ms=(time.time() - t0) * 1000,
                                         finished_at=time.time())
                if attempt <= retries:
                    continue
                return self._failure(node, on_error, err)
            except CancelledError:
                pool.shutdown(wait=False)
                db.update_node_execution(exec_id, status="cancelled",
                                         error="Run cancelled.",
                                         duration_ms=(time.time() - t0) * 1000,
                                         finished_at=time.time())
                return {"status": "cancelled"}
            except NodeError as exc:
                pool.shutdown(wait=False)
                db.update_node_execution(
                    exec_id, status="failed", error=str(exc),
                    duration_ms=(time.time() - t0) * 1000, finished_at=time.time())
                if attempt <= retries:
                    continue
                return self._failure(node, on_error, str(exc))
            except Exception as exc:
                pool.shutdown(wait=False)
                db.update_node_execution(
                    exec_id, status="failed", error=f"Unexpected error: {exc}",
                    duration_ms=(time.time() - t0) * 1000, finished_at=time.time())
                if attempt <= retries:
                    continue
                return self._failure(node, on_error, str(exc))

    def _failure(self, node, on_error, err):
        if on_error == "continue":
            return {"status": "succeeded", "output": None, "branch": None}
        return {"status": "failed", "error": f"Node '{node.get('name', node['id'])}' "
                                             f"({node['type']}) failed: {err}"}

    def _handle_approval(self, run_id, exec_id, node, ap, live, t0):
        approval = db.create_approval(run_id, node, ap.message, ap.payload,
                                      ap.ttl_seconds)
        db.update_node_execution(exec_id, status="waiting_approval",
                                 inputs={"message": ap.message,
                                         "payload": ap.payload})
        db.update_run(run_id, status="waiting_approval")
        live["approval"].clear()
        waited = live["approval"].wait(timeout=ap.ttl_seconds)
        if live["cancel"].is_set():
            db.expire_approval(approval["id"])
            db.update_node_execution(exec_id, status="cancelled",
                                     error="Run cancelled while waiting for approval.",
                                     duration_ms=(time.time() - t0) * 1000,
                                     finished_at=time.time())
            return {"status": "cancelled"}
        current = db.get_approval(approval["id"])
        db.update_run(run_id, status="running")
        if not waited or current is None or current["status"] == "pending":
            db.expire_approval(approval["id"])
            err = (f"Approval expired after {ap.ttl_seconds}s without a decision.")
            db.update_node_execution(exec_id, status="failed", error=err,
                                     duration_ms=(time.time() - t0) * 1000,
                                     finished_at=time.time())
            return self._failure(node, "stop", err)
        if current["status"] == "rejected":
            err = f"Rejected by {current.get('decided_by') or 'approver'}."
            db.update_node_execution(exec_id, status="failed", error=err,
                                     duration_ms=(time.time() - t0) * 1000,
                                     finished_at=time.time())
            return self._failure(node, "stop", err)
        output = {"approved": True, "decided_by": current.get("decided_by"),
                  "decided_at": current.get("decided_at"), "payload": ap.payload}
        db.update_node_execution(exec_id, status="succeeded", outputs=output,
                                 duration_ms=(time.time() - t0) * 1000,
                                 finished_at=time.time())
        return {"status": "succeeded", "output": output, "branch": None}


def _jsonable(value):
    import json
    try:
        json.dumps(value)
        return value
    except (TypeError, ValueError):
        return str(value)
