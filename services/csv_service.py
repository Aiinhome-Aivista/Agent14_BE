"""
services/csv_service.py
Reads CSV files from a local/mounted path → inserts into telemetry_events
→ triggers LLM exception analysis.
"""
import csv, glob, os
from datetime import datetime, UTC
from utils.logger import get_logger
from database.db_connection import query, execute_many
from services.connector_config_service import get_config

log = get_logger("csv_service")


def test_connection() -> dict:
    cfg = get_config("csv")
    if not cfg:
        return {"ok": False, "message": "Connector not configured"}
    path = cfg.get("file_path", "")
    if not path:
        return {"ok": False, "message": "file_path not set"}
    files = glob.glob(path)
    if not files:
        return {"ok": False, "message": f"No files matched: {path}"}
    return {"ok": True, "message": f"Found {len(files)} file(s)", "files": files[:5]}


def _ingest_file(fpath, delimiter, encoding, plant_col, dept_col, machine_col, skip_rows, source="csv"):
    rows_data = []
    errors = []
    try:
        with open(fpath, newline="", encoding=encoding, errors="replace") as f:
            reader = csv.DictReader(f, delimiter=delimiter)
            for i, row in enumerate(reader):
                if i < skip_rows:
                    continue
                try:
                    try:
                        ts = datetime.fromisoformat(row.get("event_time", ""))
                    except Exception:
                        ts = datetime.now(UTC)
                    rows_data.append((
                        row.get(plant_col, row.get("plant", "unknown")),
                        row.get(dept_col,  row.get("department", "")),
                        row.get(machine_col, row.get("machine", "")),
                        row.get("line", ""),
                        row.get("metric", row.get("parameter", "unknown")),
                        float(row.get("value", 0)),
                        row.get("unit", ""),
                        source,
                        ts,
                    ))
                except Exception as re:
                    errors.append(str(re))
    except Exception as fe:
        errors.append(f"{fpath}: {fe}")
        return {"upserted": 0, "errors": errors}

    if rows_data:
        try:
            execute_many(
                "INSERT INTO telemetry_events "
                "(plant,department,machine,line,metric,value,unit,source,event_time) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                rows_data,
            )
        except Exception as e:
            errors.append(str(e))
            return {"upserted": 0, "errors": errors}

    return {"upserted": len(rows_data), "errors": errors[:5]}


def sync() -> dict:
    cfg = get_config("csv")
    if not cfg or not cfg.get("enabled"):
        return {"skipped": True, "reason": "disabled or not configured"}

    files = glob.glob(cfg.get("file_path", ""))
    if not files:
        return {"fetched": 0, "upserted": 0, "files": 0}

    total_upserted, all_errors = 0, []
    for fpath in files:
        r = _ingest_file(
            fpath,
            cfg.get("delimiter", ","),
            cfg.get("encoding", "utf-8"),
            cfg.get("plant_col", "plant"),
            cfg.get("dept_col", "department"),
            cfg.get("machine_col", "machine"),
            int(cfg.get("skip_rows", 0)),
            source="csv",
        )
        total_upserted += r.get("upserted", 0)
        all_errors.extend(r.get("errors", []))

    if total_upserted > 0:
        _trigger_analysis("csv")

    return {"fetched": total_upserted, "upserted": total_upserted,
            "files": len(files), "errors": all_errors[:10]}


def _trigger_analysis(source):
    try:
        from services.exception_service import run_llm_analysis
        run_llm_analysis(source=source)
    except Exception as e:
        log.error("csv_service: LLM analysis failed: %s", e)
