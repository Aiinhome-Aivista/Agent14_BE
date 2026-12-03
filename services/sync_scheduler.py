"""
services/sync_scheduler.py
APScheduler-based sync scheduler. Runs CSV and FTP syncs every configured interval.
"""
import os
from utils.logger import get_logger

log = get_logger("sync_scheduler")
_scheduler = None
_jobs: dict[str, object] = {}


def _get_scheduler():
    global _scheduler
    if _scheduler is None:
        from apscheduler.schedulers.background import BackgroundScheduler
        _scheduler = BackgroundScheduler(daemon=True)
    return _scheduler

def _run_escalations():
    from services.escalation_service import process_escalations
    try:
        process_escalations()
    except Exception as e:
        log.error("Error running process_escalations: %s", e)


def _run_sync(name: str):
    from database.db_connection import query
    from datetime import datetime, UTC
    started = datetime.now(UTC)
    log.info("sync_start connector=%s", name)
    try:
        if name == "csv":
            from services.csv_service import sync
        else:
            from services.ftp_service import sync

        result = sync()
        status = "success" if not result.get("errors") else "partial"
        query(
            "INSERT INTO sync_logs (connector,started_at,finished_at,status,fetched,upserted,files_count) "
            "VALUES (%s,%s,NOW(),%s,%s,%s,%s)",
            (name, started, status,
             result.get("fetched", 0), result.get("upserted", 0), result.get("files", 0)),
            commit=True,
        )
        query("UPDATE connector_configs SET last_sync_at=NOW(), last_status=%s, last_error=NULL "
              "WHERE name=%s", (status, name), commit=True)
        log.info("sync_done connector=%s upserted=%s", name, result.get("upserted"))
    except Exception as e:
        log.error("sync_error connector=%s error=%s", name, e)
        query("INSERT INTO sync_logs (connector,started_at,finished_at,status,error) "
              "VALUES (%s,%s,NOW(),'failed',%s)", (name, started, str(e)[:500]), commit=True)
        query("UPDATE connector_configs SET last_status='failed', last_error=%s WHERE name=%s",
              (str(e)[:500], name), commit=True)

def trigger(name: str) -> dict:
    name = name.lower().strip()

    try:
        if name == "ftp":
            from services import ftp_service
            result = ftp_service.sync()

        elif name == "csv":
            from services import csv_service
            result = csv_service.sync()

        else:
            return {
                "connector": name,
                "triggered": False,
                "error": f"Unsupported connector: {name}"
            }

        return {
            "connector": name,
            "triggered": True,
            "result": result
        }

    except Exception as e:
        return {
            "connector": name,
            "triggered": False,
            "error": str(e)
        }
def schedule(name: str):
    from services.connector_config_service import get_config
    sch = _get_scheduler()
    cfg = get_config(name) or {}
    interval = int(cfg.get("sync_interval", 60))
    job_id = f"sync_{name}"
    if job_id in _jobs:
        try: sch.remove_job(job_id)
        except Exception: pass
    job = sch.add_job(_run_sync, "interval", seconds=interval, id=job_id,
                      args=[name], replace_existing=True)
    _jobs[job_id] = job
    log.info("scheduled connector=%s interval=%ss", name, interval)


def unschedule(name: str):
    sch = _get_scheduler()
    job_id = f"sync_{name}"
    try:
        sch.remove_job(job_id)
        _jobs.pop(job_id, None)
        log.info("unscheduled connector=%s", name)
    except Exception: pass


def start():
    from database.db_connection import query
    sch = _get_scheduler()
    if not sch.running:
        sch.start()
        log.info("scheduler started")
    
    # Schedule ticket escalations job to run every 60 seconds
    if "escalations" not in _jobs:
        job = sch.add_job(_run_escalations, "interval", seconds=60, id="escalations", replace_existing=True)
        _jobs["escalations"] = job
        log.info("scheduled ticket escalations job interval=60s")

    # Schedule all enabled connectors
    rows = query("SELECT name FROM connector_configs WHERE enabled=1")
    for row in rows:
        schedule(row["name"])
