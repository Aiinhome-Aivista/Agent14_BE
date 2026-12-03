"""
controllers/audit_controller.py
"""
from flask import request
from database.db_connection import query
from utils.responses import ok
from utils.validators import clamp_int


def list_audit():
    limit = clamp_int(request.args.get("limit"), 100, 1, 1000)
    rows = query(
        "SELECT a.id, a.action, a.entity, a.entity_id, a.ip_addr, a.created_at, "
        "       u.email AS user_email "
        "FROM audit_logs a LEFT JOIN users u ON u.id = a.user_id "
        "ORDER BY a.id DESC LIMIT %s", (limit,))
    return ok(rows)
