"""
controllers/notification_controller.py
"""
from flask import request, g
from database.db_connection import query
from utils.responses import ok, not_found
from utils.validators import clamp_int


def list_notifications():
    limit = clamp_int(request.args.get("limit"), 50, 1, 200)
    rows = query(
        "SELECT id, channel, subject, body, read_flag, sent_at "
        "FROM notifications WHERE user_id=%s OR user_id IS NULL "
        "ORDER BY sent_at DESC LIMIT %s",
        (g.current_user["id"], limit))
    return ok(rows)


def mark_read(nid: int):
    res = query("UPDATE notifications SET read_flag=1 WHERE id=%s AND "
                "(user_id=%s OR user_id IS NULL)",
                (nid, g.current_user["id"]), commit=True)
    if not res["rowcount"]:
        return not_found()
    return ok({"id": nid, "read": True})


def unread_count():
    row = query(
        "SELECT COUNT(*) AS c FROM notifications "
        "WHERE (user_id=%s OR user_id IS NULL) AND read_flag=0",
        (g.current_user["id"],), fetchone=True)
    return ok({"unread": row["c"]})
