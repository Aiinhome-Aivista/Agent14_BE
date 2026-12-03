"""
controllers/deviation_controller.py
List + update deviations.
"""
from flask import request, g
from database.db_connection import query
from utils.responses import ok, fail, not_found
from utils.validators import clamp_int


def list_deviations():
    severity = request.args.get("severity")
    status = request.args.get("status")

    sql = "SELECT * FROM deviations WHERE 1=1"
    params = []

    if severity:
        sql += " AND severity=%s"
        params.append(severity)

    if status:
        sql += " AND status=%s"
        params.append(status)

    sql += " ORDER BY event_time DESC"

    return ok(query(sql, tuple(params)))


def get_deviation(dev_id: int):
    row = query("SELECT * FROM deviations WHERE id=%s", (dev_id,), fetchone=True)
    if not row:
        return not_found("Deviation not found")
    rca = query("SELECT * FROM rca_records WHERE deviation_id=%s ORDER BY id DESC LIMIT 1",
                (dev_id,), fetchone=True)
    return ok({"deviation": row, "rca": rca})


def update_status(dev_id: int):
    data = request.get_json(silent=True) or {}
    new_status = data.get("status")
    if new_status not in ("open", "acknowledged", "resolved", "suppressed"):
        return fail("Invalid status", 400)
    res = query("UPDATE deviations SET status=%s WHERE id=%s",
                (new_status, dev_id), commit=True)
    if not res["rowcount"]:
        return not_found("Deviation not found")
    return ok({"id": dev_id, "status": new_status})
