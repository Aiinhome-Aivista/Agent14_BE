"""
services/exception_service.py

Full LLM pipeline:
  1. Pull recent telemetry_events
  2. LLM → find exceptions → store in deviations
  3. Same exception ≥ TREND_THRESHOLD times → trend_alert + auto ticket
  4. LLM → RCA (root cause + solution) → rca_records
"""
import json
from datetime import datetime, UTC
from utils.logger import get_logger
from database.db_connection import query, execute_many
from services.llm_service import chat as llm_chat

log = get_logger("exception_service")

TREND_THRESHOLD  = 3
ANALYSIS_WINDOW  = 500
ANALYSIS_SYSTEM  = """You are APEA Exception Detector. Analyze telemetry data and identify anomalies.
Return a JSON array of exception objects. Each object must have:
  plant, department, machine, metric, expected (float), actual (float),
  severity (low|medium|high|critical), confidence (0-1), description (string).
Return ONLY the JSON array, no markdown, no prose."""

RCA_SYSTEM = """You are APEA RCA Agent. Given an exception, provide root cause analysis.
Return a JSON object with keys: root_cause (string), solution (string), confidence (0-1).
Return ONLY the JSON object, no markdown, no prose."""


def run_llm_analysis(source: str = "csv") -> dict:
    rows = query(
        "SELECT plant,department,machine,line,metric,value,unit,event_time "
        "FROM telemetry_events WHERE source=%s ORDER BY event_time DESC LIMIT %s",
        (source, ANALYSIS_WINDOW),
    )
    if not rows:
        return {"exceptions_found": 0}

    telemetry_json = json.dumps(rows, default=str)
    try:
        raw = llm_chat(
            [{"role": "system", "content": ANALYSIS_SYSTEM},
             {"role": "user",   "content": f"Telemetry data:\n{telemetry_json}"}],
            temperature=0.1, max_tokens=2000,
        )
        # strip markdown fences if present
        raw = raw.strip()
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"): raw = raw[4:]
        exceptions = json.loads(raw)
        if not isinstance(exceptions, list): exceptions = []
    except Exception as e:
        log.error("exception_service: LLM parse error: %s", e)
        return {"exceptions_found": 0}

    stored_ids = []
    for exc in exceptions:
        try:
            dev_id = _store_deviation(exc, source)
            stored_ids.append(dev_id)
            _check_trend_and_ticket(exc, dev_id)
        except Exception as e:
            log.error("exception_service: store error: %s", e)

    return {"exceptions_found": len(exceptions), "deviation_ids": stored_ids}


def _store_deviation(exc, source) -> int:
    expected = exc.get("expected")
    actual   = exc.get("actual")
    try:
        pct = round(abs(float(actual) - float(expected)) / float(expected) * 100, 2) if expected and float(expected) != 0 else None
    except Exception:
        pct = None

    res = query(
        "INSERT INTO deviations "
        "(plant,department,machine,metric,expected_value,actual_value,"
        " deviation_pct,severity,confidence_score,description,source,status,event_time) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'open',NOW())",
        (exc.get("plant","unknown"), exc.get("department",""), exc.get("machine",""),
         exc.get("metric","unknown"), expected, actual, pct,
         exc.get("severity","medium"), exc.get("confidence",0.75),
         exc.get("description",""), source),
        commit=True,
    )
    return res["lastrowid"]


def _check_trend_and_ticket(exc, dev_id):
    metric   = exc.get("metric","")
    plant    = exc.get("plant","")
    severity = exc.get("severity","medium")

    cnt_row = query(
        "SELECT COUNT(*) AS c FROM deviations "
        "WHERE plant=%s AND metric=%s AND severity=%s AND status='open'",
        (plant, metric, severity), fetchone=True,
    )
    count = cnt_row["c"] if cnt_row else 0

    if count >= TREND_THRESHOLD:
        _upsert_trend(plant, exc.get("department",""), exc.get("machine",""), metric, severity, count)
        _raise_ticket(exc, dev_id, is_trend=True, repeat_count=count)
    elif severity in ("high","critical"):
        _raise_ticket(exc, dev_id, is_trend=False, repeat_count=count)


def _upsert_trend(plant, dept, machine, metric, severity, count):
    existing = query(
        "SELECT id FROM trend_alerts WHERE plant=%s AND metric=%s AND severity=%s LIMIT 1",
        (plant, metric, severity), fetchone=True,
    )
    if existing:
        query("UPDATE trend_alerts SET repeat_count=%s, last_seen_at=NOW() WHERE id=%s",
              (count, existing["id"]), commit=True)
    else:
        query("INSERT INTO trend_alerts (plant,department,machine,metric,severity,repeat_count) "
              "VALUES (%s,%s,%s,%s,%s,%s)",
              (plant, dept, machine, metric, severity, count), commit=True)


def _raise_ticket(exc, dev_id, is_trend, repeat_count):
    now = datetime.now(UTC)
    # incident
    inc_res = query(
        "INSERT INTO incidents (deviation_id,title,description,severity,status,opened_at) "
        "VALUES (%s,%s,%s,%s,'open',%s)",
        (dev_id,
         f"{'[TREND] ' if is_trend else ''}{exc.get('metric','?')} — {exc.get('plant','?')}",
         exc.get("description",""), exc.get("severity","medium"), now),
        commit=True,
    )
    inc_id = inc_res["lastrowid"]

    priority = {"critical":"P1","high":"P2","medium":"P3","low":"P4"}.get(exc.get("severity","medium"),"P3")
    ticket_ref = f"TKT-{inc_id:05d}"

    t_res = query(
        "INSERT INTO tickets "
        "(incident_id,ticket_ref,plant,department,machine,issue,priority,"
        " status,is_trend,detect_time,raising_time,raw_payload) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,'open',%s,%s,%s,%s)",
        (inc_id, ticket_ref,
         exc.get("plant"), exc.get("department"), exc.get("machine"),
         exc.get("description",""), priority,
         1 if is_trend else 0,
         now, now,
         json.dumps({"repeat_count": repeat_count, "metric": exc.get("metric"),
                     "expected": exc.get("expected"), "actual": exc.get("actual")})),
        commit=True,
    )
    ticket_id = t_res["lastrowid"]
    _do_rca(dev_id, inc_id, ticket_id, exc)
    return ticket_id


def _do_rca(dev_id, inc_id, ticket_id, exc):
    try:
        raw = llm_chat(
            [{"role": "system", "content": RCA_SYSTEM},
             {"role": "user",   "content": f"Exception:\n{json.dumps(exc, default=str)}"}],
            temperature=0.2, max_tokens=600,
        )
        raw = raw.strip()
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"): raw = raw[4:]
        rca = json.loads(raw)
    except Exception as e:
        log.error("RCA LLM failed: %s", e)
        rca = {"root_cause": "Analysis pending", "solution": "Review telemetry data", "confidence": 0.5}

    query(
        "INSERT INTO rca_records (deviation_id,incident_id,ticket_id,root_cause,solution,confidence,generated_by) "
        "VALUES (%s,%s,%s,%s,%s,%s,'exception_service')",
        (dev_id, inc_id, ticket_id,
         rca.get("root_cause",""), rca.get("solution",""), rca.get("confidence",0.5)),
        commit=True,
    )
    # update ticket with rca link
    query("UPDATE trend_alerts SET ticket_id=%s WHERE ticket_id IS NULL AND metric=%s",
          (ticket_id, exc.get("metric","")), commit=True)


def raise_ticket_from_payload(data: dict) -> int:
    """Manual ticket creation from API."""
    exc = {
        "plant":       data.get("plant",""),
        "department":  data.get("department",""),
        "machine":     data.get("machine",""),
        "metric":      data.get("metric","manual"),
        "description": data.get("issue",""),
        "severity":    data.get("severity","medium"),
        "confidence":  0.9,
        "expected":    None,
        "actual":      None,
    }
    dev_id = _store_deviation(exc, "api")
    tid = _raise_ticket(exc, dev_id, is_trend=False, repeat_count=0)
    if data.get("assigned_to"):
        query("UPDATE tickets SET assigned_to=%s WHERE id=%s",
              (data["assigned_to"], tid), commit=True)
    return tid


def raise_critical_ticket_and_rca(exc: dict, dev_id: int):
    """
    Triggered by CSV upload pipeline for critical deviations.
    Deduplication: Do not create a new incident/ticket if an open one
    already exists for the same machine and metric.
    """
    machine = exc.get("machine", "")
    metric = exc.get("metric", "")
    
    # Check if active ticket exists for this machine and metric
    existing = query(
        "SELECT id FROM tickets WHERE machine=%s AND issue LIKE %s AND status IN ('open', 'in_progress') LIMIT 1",
        (machine, f"%{metric}%"), fetchone=True
    )
    
    if existing:
        log.info(f"Skipping ticket generation. Open ticket {existing['id']} already exists for machine {machine} and metric {metric}.")
        return existing["id"]
        
    log.info(f"Creating new critical incident and ticket for machine {machine}, metric {metric}.")
    return _raise_ticket(exc, dev_id, is_trend=False, repeat_count=0)
