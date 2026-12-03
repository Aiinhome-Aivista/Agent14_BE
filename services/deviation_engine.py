"""
services/deviation_engine.py
Evaluates a single telemetry event for threshold-based deviations.
Called synchronously from telemetry_controller.ingest().
"""
import os
from datetime import datetime, UTC
from utils.logger import get_logger
from database.db_connection import query

log = get_logger("deviation_engine")

_HIGH_RISK   = float(os.getenv("HIGH_RISK_THRESHOLD",   "0.80"))
_MEDIUM_RISK = float(os.getenv("MEDIUM_RISK_THRESHOLD", "0.50"))

# Simple in-memory threshold rules: metric -> (expected, tolerance_pct)
_DEFAULT_RULES: dict[str, tuple[float, float]] = {
    "temperature":  (75.0,  15.0),
    "pressure":     (100.0, 20.0),
    "vibration":    (0.5,   50.0),
    "voltage":      (220.0, 10.0),
    "current":      (10.0,  25.0),
    "rpm":          (1500.0, 10.0),
    "flow_rate":    (50.0,  20.0),
    "humidity":     (60.0,  20.0),
}


def evaluate_event(event: dict) -> dict | None:
    """
    Check a telemetry event against known thresholds.
    If a deviation is found, insert into deviations table and return it.
    Returns None if no deviation detected.
    """
    metric = (event.get("metric") or "").lower()
    value  = event.get("value")

    if value is None:
        return None

    rule = _DEFAULT_RULES.get(metric)
    if not rule:
        return None

    expected, tolerance_pct = rule
    deviation_pct = abs(float(value) - expected) / expected * 100

    if deviation_pct < tolerance_pct:
        return None

    # Classify severity
    ratio = deviation_pct / tolerance_pct
    if ratio >= 2.5:
        severity = "critical"
    elif ratio >= 1.5:
        severity = "high"
    elif ratio >= 1.0:
        severity = "medium"
    else:
        severity = "low"

    confidence = min(0.95, 0.5 + (ratio - 1.0) * 0.15)

    try:
        res = query(
            """
            INSERT INTO deviations
              (plant, department, machine, line, metric,
               expected_value, actual_value, deviation_pct,
               severity, confidence_score, detection_method,
               source, status, event_time)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'threshold',%s,'open',%s)
            """,
            (
                event.get("plant", "unknown"),
                event.get("department", ""),
                event.get("machine", ""),
                event.get("line", ""),
                metric,
                expected,
                float(value),
                round(deviation_pct, 2),
                severity,
                round(confidence, 3),
                event.get("source", "api"),
                event.get("event_time", datetime.now(UTC).isoformat()),
            ),
            commit=True,
        )
        dev_id = res["lastrowid"]
        log.info("deviation_detected id=%s severity=%s metric=%s", dev_id, severity, metric)

        # Auto-raise ticket for high/critical
        if severity in ("high", "critical"):
            try:
                from services.exception_service import _raise_ticket
                exc = {
                    "plant":       event.get("plant", "unknown"),
                    "department":  event.get("department", ""),
                    "machine":     event.get("machine", ""),
                    "metric":      metric,
                    "description": f"{metric} deviation: expected {expected}, got {value}",
                    "severity":    severity,
                    "confidence":  confidence,
                    "expected":    expected,
                    "actual":      float(value),
                }
                _raise_ticket(exc, dev_id, is_trend=False, repeat_count=1)
            except Exception as e:
                log.error("auto-ticket failed: %s", e)

        return {
            "id": dev_id,
            "metric": metric,
            "expected": expected,
            "actual": float(value),
            "deviation_pct": round(deviation_pct, 2),
            "severity": severity,
            "confidence": round(confidence, 3),
        }

    except Exception as e:
        log.error("deviation_engine insert failed: %s", e)
        return None
