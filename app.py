"""
app.py — APEA backend entrypoint.
CSV + FTP connectors. Auto-sync every 60 s → LLM exception analysis → tickets + RCA.
Run: python app.py OR gunicorn -c gunicorn_conf.py app:app
"""

import os
import uuid
import json
import math
import traceback
from datetime import datetime, UTC

import numpy as np
import pandas as pd
from dotenv import load_dotenv
from flask import Flask, g, request, jsonify
from flask_cors import CORS
from prometheus_flask_exporter import PrometheusMetrics
from werkzeug.utils import secure_filename

from database.db_connection import get_db_connection
from services.llm_deviation_service import LLMDeviationService
from services.vector_service import VectorService
from services.graph_service import GraphService
from services.exception_service import raise_critical_ticket_and_rca
import threading

from middleware.auth_middleware import require_auth, require_role
from middleware.error_handler import register_error_handlers
from utils.responses import ok
from utils.logger import get_logger, set_correlation_id

from controllers import (
    auth_controller,
    dashboard_controller,
    telemetry_controller,
    deviation_controller,
    rca_controller,
    ticket_controller,
    connector_controller,
    rag_controller,
    chat_controller,
    report_controller,
    notification_controller,
    audit_controller,
)

from services.sync_scheduler import start as start_scheduler


load_dotenv()

log = get_logger("apea")
app = Flask(__name__)

cors_origins = os.getenv("CORS_ORIGINS", "*").split(",")
CORS(app, resources={r"/api/*": {"origins": cors_origins}}, supports_credentials=False)

metrics = PrometheusMetrics(app, group_by="endpoint")
metrics.info("apea_info", "APEA backend", version="2.0.0")

# register_error_handlers(app)

API = "/api"
AUTH_URL = API + "/auth"
DASHBOARD_URL = API + "/dashboard"
TELEMETRY_URL = API + "/telemetry"
DEVIATION_URL = API + "/deviations"
RCA_URL = API + "/rca"
TICKET_URL = API + "/tickets"
CONNECTOR_URL = API + "/connectors"
RAG_URL = API + "/rag"
CHAT_URL = API + "/chat"
REPORT_URL = API + "/reports"
NOTIF_URL = API + "/notifications"
AUDIT_URL = API + "/audit"


@app.before_request
def _before():
    cid = request.headers.get("X-Correlation-Id") or uuid.uuid4().hex[:12]
    set_correlation_id(cid)
    g.start = datetime.now(UTC)
    g.cid = cid


@app.after_request
def _after(resp):
    resp.headers["X-Correlation-Id"] = getattr(g, "cid", "-")
    try:
        dur = (datetime.now(UTC) - g.start).total_seconds() * 1000
        log.info(
            "http",
            extra={
                "method": request.method,
                "path": request.path,
                "status": resp.status_code,
                "duration_ms": round(dur, 1),
            },
        )
    except Exception:
        pass
    return resp


# ── Health ────────────────────────────────────────────────────────────────────

@app.route("/", methods=["GET"])
def root():
    return ok({"service": "APEA", "version": "2.0.0"})


@app.route(API + "/health", methods=["GET"])
def health():
    return ok({"status": "healthy", "time": datetime.now(UTC).isoformat()})


# ── Auth ──────────────────────────────────────────────────────────────────────

@app.route(AUTH_URL + "/login", methods=["POST"])
def login():
    return auth_controller.login()


@app.route(AUTH_URL + "/refresh", methods=["POST"])
def token_refresh():
    return auth_controller.refresh()


@app.route(AUTH_URL + "/me", methods=["GET"])
@require_auth
def me():
    return auth_controller.me()


@app.route(AUTH_URL + "/logout", methods=["POST"])
@require_auth
def do_logout():
    return auth_controller.logout()


@app.route(AUTH_URL + "/register", methods=["POST"])
@require_auth
@require_role("admin")
def register():
    return auth_controller.register()


# ── Dashboard ─────────────────────────────────────────────────────────────────

@app.route(DASHBOARD_URL + "/stats", methods=["GET"])
@require_auth
def dashboard_stats():
    return dashboard_controller.stats()


@app.route(DASHBOARD_URL + "/severity", methods=["GET"])
@require_auth
def dashboard_severity():
    return dashboard_controller.severity_breakdown()


@app.route(DASHBOARD_URL + "/timeseries", methods=["GET"])
@require_auth
def dashboard_timeseries():
    return dashboard_controller.timeseries()


@app.route(DASHBOARD_URL + "/recent-deviations", methods=["GET"])
@require_auth
def dashboard_recent():
    return dashboard_controller.recent_deviations()


@app.route(DASHBOARD_URL + "/sla", methods=["GET"])
@require_auth
def dashboard_sla():
    return dashboard_controller.sla_metrics()


# ── Telemetry ─────────────────────────────────────────────────────────────────

@app.route(TELEMETRY_URL, methods=["POST"])
@require_auth
def telemetry_ingest():
    return telemetry_controller.ingest()


@app.route(TELEMETRY_URL, methods=["GET"])
@require_auth
def telemetry_list():
    return telemetry_controller.list_events()


# ── Deviations / Exceptions ───────────────────────────────────────────────────

@app.route(DEVIATION_URL, methods=["GET"])
@require_auth
def deviation_list():
    return deviation_controller.list_deviations()


@app.route(DEVIATION_URL + "/<int:dev_id>", methods=["GET"])
@require_auth
def deviation_get(dev_id):
    return deviation_controller.get_deviation(dev_id)


@app.route(DEVIATION_URL + "/<int:dev_id>/status", methods=["PATCH"])
@require_auth
@require_role("engineer", "admin")
def deviation_update(dev_id):
    return deviation_controller.update_status(dev_id)


# ── RCA ───────────────────────────────────────────────────────────────────────

@app.route(RCA_URL + "/generate", methods=["POST"])
@require_auth
@require_role("engineer", "admin")
def rca_generate():
    return rca_controller.generate()


@app.route(RCA_URL, methods=["GET"])
@require_auth
def rca_list():
    return rca_controller.list_rcas()


@app.route(RCA_URL + "/<int:rca_id>", methods=["GET"])
@require_auth
def rca_get(rca_id):
    return rca_controller.get_rca(rca_id)


# ── Tickets ───────────────────────────────────────────────────────────────────

@app.route(TICKET_URL, methods=["GET"])
@require_auth
def ticket_list():
    return ticket_controller.list_tickets()


@app.route(TICKET_URL, methods=["POST"])
@require_auth
@require_role("engineer", "admin")
def ticket_create():
    return ticket_controller.create_ticket()


@app.route(TICKET_URL + "/<int:tid>", methods=["GET"])
@require_auth
def ticket_get(tid):
    return ticket_controller.get_ticket(tid)


@app.route(TICKET_URL + "/<int:tid>/status", methods=["PATCH"])
@require_auth
@require_role("engineer", "admin")
def ticket_status(tid):
    return ticket_controller.update_status(tid)


# ── Connectors CSV + FTP ──────────────────────────────────────────────────────

@app.route(CONNECTOR_URL + "/<string:name>", methods=["GET"])
@require_auth
def connector_get(name):
    return connector_controller.get(name)


@app.route(CONNECTOR_URL + "/<string:name>", methods=["PUT"])
@require_auth
@require_role("admin", "engineer")
def connector_save(name):
    return connector_controller.save(name)


@app.route(CONNECTOR_URL + "/<string:name>/test", methods=["POST"])
@require_auth
@require_role("admin", "engineer")
def connector_test(name):
    return connector_controller.test(name)


@app.route(CONNECTOR_URL + "/<string:name>/sync", methods=["POST"])
@require_auth
@require_role("admin", "engineer")
def connector_sync(name):
    return connector_controller.manual_sync(name)


@app.route(CONNECTOR_URL + "/<string:name>/logs", methods=["GET"])
@require_auth
def connector_logs(name):
    return connector_controller.sync_logs(name)


@app.route(CONNECTOR_URL + "/<string:name>/toggle", methods=["POST"])
@require_auth
@require_role("admin", "engineer")
def connector_toggle(name):
    return connector_controller.toggle(name)


# ── RAG ───────────────────────────────────────────────────────────────────────

@app.route(RAG_URL + "/upload", methods=["POST"])
@require_auth
@require_role("engineer", "admin")
def rag_upload():
    return rag_controller.upload()


@app.route(RAG_URL + "/search", methods=["POST"])
@require_auth
def rag_search():
    return rag_controller.search()


@app.route(RAG_URL + "/documents", methods=["GET"])
@require_auth
def rag_docs():
    return rag_controller.list_docs()


# ── Chat ──────────────────────────────────────────────────────────────────────

@app.route(CHAT_URL + "/send", methods=["POST"])
@require_auth
def chat_send():
    return chat_controller.send()


@app.route(CHAT_URL + "/history/<string:session_id>", methods=["GET"])
@require_auth
def chat_history(session_id):
    return chat_controller.history(session_id)


@app.route(CHAT_URL + "/stream", methods=["GET"])
@require_auth
def chat_stream():
    return chat_controller.stream()


# ── Reports ───────────────────────────────────────────────────────────────────

@app.route(REPORT_URL + "/generate", methods=["GET"])
@require_auth
def report_generate():
    return report_controller.generate()


@app.route(REPORT_URL, methods=["GET"])
@require_auth
def report_list():
    return report_controller.list_reports()


# ── Notifications ─────────────────────────────────────────────────────────────

@app.route(NOTIF_URL, methods=["GET"])
@require_auth
def notif_list():
    return notification_controller.list_notifications()


@app.route(NOTIF_URL + "/<int:nid>/read", methods=["POST"])
@require_auth
def notif_read(nid):
    return notification_controller.mark_read(nid)


@app.route(NOTIF_URL + "/unread-count", methods=["GET"])
@require_auth
def notif_unread():
    return notification_controller.unread_count()


# ── Audit ─────────────────────────────────────────────────────────────────────

@app.route(AUDIT_URL, methods=["GET"])
@require_auth
@require_role("admin")
def audit_list():
    return audit_controller.list_audit()


# ── CSV Upload → MySQL JSON → LLM → Deviations ────────────────────────────────

UPLOAD_FOLDER = "uploads"
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

# Change this in .env if your table name is different:
# DEVIATION_TABLE_NAME=deviation
# or
# DEVIATION_TABLE_NAME=deviations
DEVIATION_TABLE_NAME = os.getenv("DEVIATION_TABLE_NAME", "deviations")


# ── CSV Upload → MySQL JSON → LLM Analysis → Deviations ───────────────────────

UPLOAD_FOLDER = "uploads"
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

DEVIATION_TABLE_NAME = os.getenv("DEVIATION_TABLE_NAME", "deviations")


def make_json_safe(obj):
    """
    MySQL JSON does not accept NaN, Infinity, -Infinity, or numpy values.
    This converts them into valid JSON values.
    """
    if obj is None:
        return None

    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            return None
        return obj

    if isinstance(obj, np.integer):
        return int(obj)

    if isinstance(obj, np.floating):
        if np.isnan(obj) or np.isinf(obj):
            return None
        return float(obj)

    if isinstance(obj, dict):
        return {
            str(key): make_json_safe(value)
            for key, value in obj.items()
        }

    if isinstance(obj, list):
        return [make_json_safe(item) for item in obj]

    return obj


def to_float(value):
    try:
        if value is None or value == "":
            return None
        return float(value)
    except Exception:
        return None


def clean_event_time(value):
    if value is None:
        return None

    value = str(value).strip()

    if value in ["", "null", "None", "NaN", "nan"]:
        return None

    try:
        return pd.to_datetime(value).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return None


def safe_close(cursor=None, conn=None):
    try:
        if cursor:
            cursor.close()
    except Exception:
        pass

    try:
        if conn and conn.is_connected():
            conn.close()
    except Exception:
        pass


def insert_uploaded_csv_json(filename, csv_rows):
    conn = None
    cursor = None

    try:
        conn = get_db_connection()
        cursor = conn.cursor()

        cursor.execute("""
            INSERT INTO uploaded_csv_files
            (
                filename,
                json_data
            )
            VALUES (%s, %s)
        """, (
            filename,
            json.dumps(csv_rows, default=str, allow_nan=False)
        ))

    finally:
        safe_close(cursor, conn)


def insert_deviation_record(item):
    conn = None
    cursor = None

    try:
        conn = get_db_connection()
        cursor = conn.cursor()

        plant = item.get("plant") or "Plant-1"
        department = item.get("department")
        machine = item.get("machine")
        line = item.get("line")
        metric = item.get("metric") or "productivity"

        expected_value = to_float(item.get("expected_value"))
        actual_value = to_float(item.get("actual_value"))
        deviation_pct = to_float(item.get("deviation_pct"))
        confidence_score = to_float(item.get("confidence_score"))

        severity = item.get("severity") or "low"
        detection_method = item.get("detection_method") or "llm_csv_analysis"
        description = item.get("description") or "Deviation detected by LLM from uploaded CSV."
        status = item.get("status") or "open"
        source = "csv_upload"
        event_time = clean_event_time(item.get("event_time"))

        cursor.execute(f"""
            INSERT INTO {DEVIATION_TABLE_NAME}
            (
                plant,
                department,
                machine,
                line,
                metric,
                expected_value,
                actual_value,
                deviation_pct,
                severity,
                confidence_score,
                detection_method,
                description,
                status,
                source,
                event_time
            )
            VALUES
            (
                %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s
            )
        """, (
            plant,
            department,
            machine,
            line,
            metric,
            expected_value,
            actual_value,
            deviation_pct,
            severity,
            confidence_score,
            detection_method,
            description,
            status,
            source,
            event_time
        ))

        deviation_id = cursor.lastrowid

        return {
            "id": deviation_id,
            "plant": plant,
            "department": department,
            "machine": machine,
            "line": line,
            "metric": metric,
            "expected_value": expected_value,
            "actual_value": actual_value,
            "deviation_pct": deviation_pct,
            "severity": severity,
            "confidence_score": confidence_score,
            "detection_method": detection_method,
            "description": description,
            "status": status,
            "source": source,
            "event_time": event_time
        }

    finally:
        safe_close(cursor, conn)


@app.route("/api/csv/deviation/analyze", methods=["POST"])
def upload_csv_and_analyze_deviation():
    print("CSV LLM ANALYZE ROUTE CALLED")

    try:
        if "files" not in request.files:
            return jsonify({
                "success": False,
                "message": "No CSV files uploaded. Use form-data key: files"
            }), 400

        files = request.files.getlist("files")

        if not files:
            return jsonify({
                "success": False,
                "message": "No files found"
            }), 400

        all_csv_data = []
        uploaded_files = []

        # STEP 1: Read CSV and store CSV JSON in MySQL
        for file in files:
            if not file.filename:
                continue

            if not file.filename.lower().endswith(".csv"):
                return jsonify({
                    "success": False,
                    "message": f"Only CSV files are allowed: {file.filename}"
                }), 400

            filename = secure_filename(file.filename)
            file_path = os.path.join(UPLOAD_FOLDER, filename)
            file.save(file_path)

            df = pd.read_csv(file_path)

            # Remove invalid JSON values
            df = df.replace([np.nan, np.inf, -np.inf], None)

            csv_rows = df.to_dict(orient="records")
            csv_rows = make_json_safe(csv_rows)

            file_json = {
                "filename": filename,
                "rows": csv_rows
            }

            all_csv_data.append(file_json)

            # Store uploaded CSV rows as JSON in MySQL
            insert_uploaded_csv_json(filename, csv_rows)

            uploaded_files.append(filename)

        if not all_csv_data:
            return jsonify({
                "success": False,
                "message": "No valid CSV data found"
            }), 400

        # Unified Comprehensive LLM Analysis
        print("Starting unified comprehensive LLM analysis...")
        unified_data = LLMDeviationService.analyze_csv_comprehensive(all_csv_data)
        deviations = unified_data.get("deviations", [])

        # VectorDB processing
        vector_status = "Skipped"
        vector_error = None
        try:
            print("Starting VectorDB processing...")
            VectorService.store_semantic_chunks(unified_data, all_csv_data)
            vector_status = "Success"
        except Exception as e:
            print(f"VectorDB error: {e}")
            vector_status = "Failed"
            vector_error = str(e)

        # Knowledge Graph processing
        graph_status = "Skipped"
        graph_error = None
        try:
            print("Starting Knowledge Graph processing...")
            GraphService.store_and_generate_graph(unified_data, all_csv_data)
            graph_status = "Success"
        except Exception as e:
            print(f"Knowledge Graph error: {e}")
            graph_status = "Failed"
            graph_error = str(e)

        print("DEVIATIONS FROM LLM:", deviations)

        if not deviations:
            return jsonify({
                "success": False,
                "message": "LLM analyzed the CSV but returned 0 deviation records.",
                "uploaded_files": uploaded_files,
                "deviations_created": 0,
                "data": []
            }), 422

        if not isinstance(deviations, list):
            return jsonify({
                "success": False,
                "message": f"LLM response must be a list. Got: {type(deviations)}"
            }), 500

        # STEP 3: Insert only LLM-generated deviations into MySQL
        inserted_deviations = []

        for item in deviations:
            if not isinstance(item, dict):
                continue

            inserted = insert_deviation_record(item)
            inserted_deviations.append(inserted)
            
            # Post-processing: If critical, create incident/ticket/RCA
            if inserted.get("severity") == "critical":
                try:
                    raise_critical_ticket_and_rca(inserted, inserted.get("id"))
                except Exception as ex:
                    print(f"Error creating ticket/RCA for deviation {inserted.get('id')}: {ex}")

        if not inserted_deviations:
            return jsonify({
                "success": False,
                "message": "LLM returned data, but no valid deviation objects were inserted.",
                "uploaded_files": uploaded_files,
                "deviations_created": 0,
                "data": []
            }), 422

        return jsonify({
            "success": True,
            "message": "CSV uploaded, analyzed by LLM (with summaries), embedded into VectorDB, and stored into ArangoDB successfully.",
            "uploaded_files": uploaded_files,
            "deviations_created": len(inserted_deviations),
            "data": inserted_deviations,
            "summaries": {
                "technical_summary": unified_data.get("technical_summary"),
                "contextual_summary": unified_data.get("contextual_summary"),
                "geographical_context": unified_data.get("geographical_context"),
                "production_summary": unified_data.get("production_summary"),
                "production_trends": unified_data.get("production_trends")
            },
            "vector_status": vector_status,
            "vector_error": vector_error,
            "graph_status": graph_status,
            "graph_error": graph_error
        }), 200

    except Exception as e:
        print("CSV LLM DEVIATION ERROR:")
        traceback.print_exc()

        return jsonify({
            "success": False,
            "message": str(e),
            "traceback": traceback.format_exc()
        }), 500

# ── Startup ───────────────────────────────────────────────────────────────────

def _bootstrap():
    if os.getenv("APEA_DISABLE_SCHEDULER", "0") != "1":
        try:
            start_scheduler()
        except Exception:
            log.exception("scheduler_start_failed")


_bootstrap()

if __name__ == "__main__":
    port = int(os.getenv("APP_PORT", "3019"))
    host = os.getenv("APP_HOST", "0.0.0.0")
    debug = os.getenv("APP_ENV", "development") != "production"
    app.run(host=host, port=port, debug=debug, use_reloader=False)