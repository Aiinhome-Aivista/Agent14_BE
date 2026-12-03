"""
controllers/dashboard_controller.py
Aggregated KPIs for the dashboard.
"""
from flask import request
from database.db_connection import query
from utils.responses import ok
from utils.validators import clamp_int


def stats():
    """Top-level KPI cards."""
    total_dev = query("SELECT COUNT(*) AS c FROM deviations", fetchone=True)["c"]
    open_dev = query(
        "SELECT COUNT(*) AS c FROM deviations WHERE status='open'", fetchone=True)["c"]
    critical = query(
        "SELECT COUNT(*) AS c FROM deviations WHERE severity='critical' AND status='open'",
        fetchone=True)["c"]
    open_tickets = query(
        "SELECT COUNT(*) AS c FROM tickets WHERE status NOT IN ('Closed','Resolved','Done')",
        fetchone=True)["c"]
    last_24h = query(
        "SELECT COUNT(*) AS c FROM telemetry_events WHERE event_time >= NOW() - INTERVAL 24 HOUR",
        fetchone=True)["c"]

    return ok({
        "deviations_total": total_dev,
        "deviations_open": open_dev,
        "critical_open": critical,
        "tickets_open": open_tickets,
        "telemetry_24h": last_24h,
    })


def severity_breakdown():
    rows = query(
        "SELECT severity, COUNT(*) AS count FROM deviations "
        "WHERE created_at >= NOW() - INTERVAL 7 DAY GROUP BY severity"
    )
    return ok(rows)


def timeseries():
    hours = clamp_int(request.args.get("hours"), 24, 1, 24 * 7)
    rows = query(
        "SELECT DATE_FORMAT(event_time, '%%Y-%%m-%%d %%H:00') AS bucket, "
        "       COUNT(*) AS events, AVG(value) AS avg_value "
        "FROM telemetry_events WHERE event_time >= NOW() - INTERVAL %s HOUR "
        "GROUP BY bucket ORDER BY bucket",
        (hours,),
    )
    return ok(rows)


def recent_deviations():
    limit = clamp_int(request.args.get("limit"), 25, 1, 100)
    rows = query(
        "SELECT id, plant, department,machine, line, metric, expected_value, actual_value, severity, "
        "       confidence_score, status, event_time,created_at FROM deviations "
        "ORDER BY event_time DESC LIMIT %s", (limit,))
    return ok(rows)


def sla_metrics():
    """Simple SLA: % deviations resolved within 4 hours (last 7 days)."""
    total = query(
        "SELECT COUNT(*) AS c FROM deviations "
        "WHERE created_at >= NOW() - INTERVAL 7 DAY", fetchone=True)["c"] or 0
    met = query(
        "SELECT COUNT(*) AS c FROM deviations "
        "WHERE created_at >= NOW() - INTERVAL 7 DAY "
        "  AND status IN ('resolved','suppressed') "
        "  AND TIMESTAMPDIFF(MINUTE, created_at, updated_at) <= 240",
        fetchone=True)["c"] or 0
    pct = round((met / total) * 100, 1) if total else 100.0
    return ok({"window_days": 7, "total": total, "met": met, "sla_pct": pct, "target_pct": 95.0})
