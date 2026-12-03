"""
controllers/connector_controller.py
CRUD + test + manual-trigger for CSV and FTP connectors.
"""
from flask import request, g
from database.db_connection import query
from services.connector_config_service import get_config, upsert_config
from services import csv_service, ftp_service, sync_scheduler
from utils.responses import ok, fail
from utils.validators import clamp_int, safe_str

ALLOWED = ("csv", "ftp")


def _check(name):
    if name not in ALLOWED:
        return fail(f"Unknown connector '{name}'. Allowed: {ALLOWED}", 400)


def get(name):
    err = _check(name)
    if err: return err
    cfg = get_config(name)
    if not cfg:
        return ok({"connector": name, "configured": False, "enabled": False})
    cfg.pop("password_enc", None)
    cfg["configured"] = True
    return ok(cfg)


def save(name):
    err = _check(name)
    if err: return err
    payload = request.get_json(silent=True) or {}

    if name == "csv":
        fields = {
            "file_path":    safe_str(payload.get("file_path"), 1024),
            "delimiter":    safe_str(payload.get("delimiter", ","), 4),
            "encoding":     safe_str(payload.get("encoding", "utf-8"), 32),
            "plant_col":    safe_str(payload.get("plant_col", "plant"), 128),
            "dept_col":     safe_str(payload.get("dept_col", "department"), 128),
            "machine_col":  safe_str(payload.get("machine_col", "machine"), 128),
            "skip_rows":    clamp_int(payload.get("skip_rows", 0), 0, 0, 10),
            "sync_interval": clamp_int(payload.get("sync_interval"), 60, 15, 3600),
        }
    else:
        fields = {
            "host":          safe_str(payload.get("host"), 512),
            "port":          clamp_int(payload.get("port", 21), 21, 1, 65535),
            "username":      safe_str(payload.get("username"), 255),
            "remote_dir":    safe_str(payload.get("remote_dir") or payload.get("folder") or "/", 1024),
            "file_pattern":  safe_str(payload.get("file_pattern", "*.csv"), 128),
            "protocol":      safe_str(payload.get("protocol", "ftp"), 16),
            "sync_interval": clamp_int(payload.get("sync_interval"), 60, 15, 3600),
        }
        if "password" in payload:
            fields["_raw_password"] = payload["password"]

    cfg = upsert_config(name, fields, user_id=g.current_user["id"])
    return ok(cfg, "saved")


def test(name):
    err = _check(name)
    if err: return err
    fn = csv_service.test_connection if name == "csv" else ftp_service.test_connection
    return ok(fn())


def manual_sync(name):
    err = _check(name)
    if err: return err
    result = sync_scheduler.trigger(name)
    return ok(result)


def sync_logs(name):
    err = _check(name)
    if err: return err
    limit = clamp_int(request.args.get("limit"), 20, 1, 200)
    rows = query(
        "SELECT * FROM sync_logs WHERE connector=%s ORDER BY started_at DESC LIMIT %s",
        (name, limit),
    )
    return ok(rows)


def toggle(name):
    err = _check(name)
    if err: return err
    cfg = get_config(name)
    if not cfg:
        return fail("Connector not configured yet", 400)
    new_state = 0 if cfg.get("enabled") else 1
    query("UPDATE connector_configs SET enabled=%s WHERE name=%s",
          (new_state, name), commit=True)
    if new_state:
        sync_scheduler.schedule(name)
    else:
        sync_scheduler.unschedule(name)
    return ok({"connector": name, "enabled": bool(new_state)})
