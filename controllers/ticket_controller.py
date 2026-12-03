"""
controllers/ticket_controller.py
Full ticket management — auto-created by exception_service, also manual.
Fields: plant, department, machine, ticket_ref, issue, assigned_to,
        priority, status, detect_time, raising_time.
"""
from flask import request
from database.db_connection import query
from utils.responses import ok, fail, created, not_found
from utils.validators import clamp_int, require_fields, safe_str


def list_tickets():
    status   = request.args.get("status")
    priority = request.args.get("priority")
    plant    = request.args.get("plant")

    sql = """
        SELECT t.id, t.ticket_ref, t.plant, t.department, t.machine,
               t.issue, t.assigned_to, t.priority, t.status,
               t.is_trend, t.detect_time, t.raising_time,
               r.root_cause, r.solution
        FROM tickets t
        LEFT JOIN rca_records r ON r.ticket_id = t.id
        WHERE 1=1
    """

    params = []

    if status:
        sql += " AND t.status=%s"
        params.append(status)

    if priority:
        sql += " AND t.priority=%s"
        params.append(priority)

    if plant:
        sql += " AND t.plant=%s"
        params.append(plant)

    sql += " ORDER BY t.raising_time DESC"

    return ok(query(sql, tuple(params)))


def get_ticket(tid):
    row = query(
        """SELECT t.*, r.root_cause, r.solution, r.confidence AS rca_confidence
           FROM tickets t LEFT JOIN rca_records r ON r.ticket_id=t.id
           WHERE t.id=%s""", (tid,), fetchone=True)
    if not row: return not_found("Ticket not found")
    return ok(row)


def create_ticket():
    data = request.get_json(silent=True) or {}
    missing = require_fields(data, ["plant", "issue"])
    if missing:
        return fail(f"Missing fields: {missing}", 400)

    from services.exception_service import raise_ticket_from_payload
    tid = raise_ticket_from_payload(data)
    return created({"id": tid}, "Ticket created")


def update_status(tid):
    data   = request.get_json(silent=True) or {}
    status = data.get("status")
    if status not in ("open", "in_progress", "resolved", "closed"):
        return fail("Invalid status", 400)
    res = query("UPDATE tickets SET status=%s WHERE id=%s", (status, tid), commit=True)
    if not res["rowcount"]: return not_found("Ticket not found")
    return ok({"id": tid, "status": status})
