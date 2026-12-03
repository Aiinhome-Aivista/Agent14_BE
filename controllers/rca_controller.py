"""
controllers/rca_controller.py
On-demand RCA generation for a given deviation, persisted to rca_records.
"""
import json
from flask import request

from database.db_connection import query
from agents.workflow_graph import run as run_workflow
from utils.responses import ok, fail, not_found


def generate():
    """POST { deviation_id } — runs the LangGraph workflow and stores the RCA."""
    data = request.get_json(silent=True) or {}
    dev_id = data.get("deviation_id")
    if not dev_id:
        return fail("deviation_id required", 400)
    dev = query("SELECT * FROM deviations WHERE id=%s", (dev_id,), fetchone=True)
    if not dev:
        return not_found("Deviation not found")

    event = {
        "plant": dev["plant"], "line": dev["line"], "metric": dev["metric"],
        "value": dev["actual_value"],
        "event_time": dev["event_time"].isoformat() if dev.get("event_time") else None,
    }
    final = run_workflow(event, dev)
    rca = final.get("rca") or {}
    citations = final.get("citations") or []
    actions = final.get("actions") or []

    res = query(
        "INSERT INTO rca_records (deviation_id, hypotheses, root_cause, recommendation, "
        "confidence, evidence, generated_by) VALUES (%s,%s,%s,%s,%s,%s,%s)",
        (dev_id, json.dumps([rca.get("summary", "")]), rca.get("summary", ""),
         json.dumps(actions, default=str), rca.get("confidence", 0.0),
         json.dumps(citations, default=str), "langgraph_rca_agent"),
        commit=True,
    )

    return ok({
        "rca_id": res["lastrowid"],
        "deviation_id": dev_id,
        "summary": rca.get("summary"),
        "confidence": rca.get("confidence"),
        "actions": actions,
        "citations": citations,
        "workflow_logs": final.get("logs", []),
    })


def list_rcas():
    rows = query("SELECT id, deviation_id, root_cause,solution, confidence, created_at "
                 "FROM rca_records ORDER BY id DESC LIMIT 100")
    return ok(rows)


def get_rca(rca_id: int):
    row = query("SELECT * FROM rca_records WHERE id=%s", (rca_id,), fetchone=True)
    if not row:
        return not_found()
    return ok(row)
