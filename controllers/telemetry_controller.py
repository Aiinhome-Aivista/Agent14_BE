"""
controllers/telemetry_controller.py
Ingest + list telemetry events. Can also publish to Kafka.
"""
from flask import request
from datetime import datetime

from database.db_connection import query
from utils.responses import ok, created, fail
from utils.validators import require_fields, clamp_int
from utils.logger import get_logger
from services.deviation_engine import evaluate_event
from kafka_ext.producer import publish_event

log = get_logger(__name__)


def ingest():
    """POST a single telemetry event. Auto-runs deviation evaluation."""
    data = request.get_json(silent=True) or {}
    missing = require_fields(data, ["plant", "line", "metric", "value"])
    if missing:
        return fail(f"Missing fields: {missing}", 400)

    event_time = data.get("event_time")
    try:
        ts = datetime.fromisoformat(event_time) if event_time else datetime.utcnow()
    except Exception:
        ts = datetime.utcnow()

    res = query(
        "INSERT INTO telemetry_events (plant, line, metric, value, unit, source, event_time) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s)",
        (data["plant"], data["line"], data["metric"], float(data["value"]),
         data.get("unit"), data.get("source", "api"), ts),
        commit=True,
    )
    event = {
        "id": res["lastrowid"], "plant": data["plant"], "line": data["line"],
        "metric": data["metric"], "value": float(data["value"]),
        "event_time": ts.isoformat(),
    }

    # Fire-and-forget Kafka publish; failure should not break ingest
    try:
        publish_event("telemetry", event)
    except Exception as e:
        log.warning("Kafka publish failed: %s", e)

    # Synchronous deviation evaluation
    deviation = evaluate_event(event)
    return created({"event": event, "deviation": deviation})


def list_events():
    limit = clamp_int(request.args.get("limit"), 50, 1, 500)
    plant = request.args.get("plant")
    metric = request.args.get("metric")
    sql = ("SELECT id, plant, line, metric, value, unit, event_time, source "
           "FROM telemetry_events WHERE 1=1")
    params: list = []
    if plant:
        sql += " AND plant=%s"
        params.append(plant)
    if metric:
        sql += " AND metric=%s"
        params.append(metric)
    sql += " ORDER BY event_time DESC LIMIT %s"
    params.append(limit)
    return ok(query(sql, tuple(params)))
