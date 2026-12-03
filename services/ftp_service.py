"""
services/ftp_service.py
Downloads CSV files from FTP/FTPS/SFTP → delegates to csv_service._ingest_file.
"""
import os, fnmatch, tempfile
from database.db_connection import get_db_connection
from utils.logger import get_logger
from services.connector_config_service import get_config, get_secret

log = get_logger("ftp_service")

def normalize_ftp_config(config: dict) -> dict:
    base_url = config.get("base_url") or ""

    host = config.get("host")
    port = config.get("port") or 21

    if not host and base_url:
        if ":" in base_url:
            host, port_text = base_url.rsplit(":", 1)
            port = int(port_text or 21)
        else:
            host = base_url

    password = (
        config.get("password")
        or get_secret("ftp", "password")
        or config.get("password_enc")
        or config.get("password_encrypted")
        or ""
    )

    folder = (
        config.get("remote_dir")
        or config.get("folder")
        or config.get("project_or_table")
        or config.get("folder_path")
        or "/"
    )

    return {
        **config,
        "host": host,
        "port": int(port or 21),
        "username": config.get("username"),
        "password": password,
        "remote_dir": folder,
        "folder": folder,
        "file_pattern": config.get("file_pattern") or "*.csv",
        "delimiter": config.get("delimiter") or ",",
        "encoding": config.get("encoding") or "utf-8",
        "plant_col": config.get("plant_col") or "plant",
        "dept_col": config.get("dept_col") or "department",
        "machine_col": config.get("machine_col") or "machine",
        "skip_rows": config.get("skip_rows") or 0,
    }

def _make_client(cfg):
    from ftplib import FTP, FTP_TLS

    cfg = normalize_ftp_config(cfg)

    proto = cfg.get("protocol", "ftp").lower()
    host = cfg.get("host")
    port = int(cfg.get("port", 21))
    username = cfg.get("username", "")
    password = cfg.get("password", "")

    if not host:
        raise Exception("FTP host missing. Check connector_configs.base_url")

    if not username:
        raise Exception("FTP username missing. Check connector_configs.username")

    if not password:
        raise Exception("FTP password missing. Check connector password storage")

    log.info("FTP connecting host=%s port=%s username=%s proto=%s", host, port, username, proto)

    if "sftp" in proto:
        import paramiko
        t = paramiko.Transport((host, int(cfg.get("port", 22))))
        t.connect(username=username, password=password)
        return paramiko.SFTPClient.from_transport(t), "sftp"

    if "tls" in proto or "ftps" in proto:
        c = FTP_TLS()
        c.connect(host, port, timeout=30)
        c.login(username, password)
        c.prot_p()
        return c, "ftps"

    c = FTP()
    c.connect(host, port, timeout=30)
    c.login(username, password)
    return c, "ftp"
def test_connection() -> dict:
    cfg = get_config("ftp")
    if not cfg:
        return {"ok": False, "message": "Connector not configured"}

    cfg = normalize_ftp_config(cfg)

    if not cfg.get("host"):
        return {"ok": False, "message": "host not set"}

    try:
        client, proto = _make_client(cfg)
        remote_dir = cfg.get("remote_dir") or "/"

        if proto == "sftp":
            files = client.listdir(remote_dir)
            client.close()
        else:
            client.cwd(remote_dir)
            files = client.nlst()
            client.quit()

        return {
            "ok": True,
            "message": f"Connected via {proto.upper()} — {len(files)} item(s)",
            "remote_dir": remote_dir,
            "files": files[:20],
        }

    except Exception as e:
        return {"ok": False, "message": str(e)}
def sync() -> dict:
    cfg = get_config("ftp")
    if not cfg or not cfg.get("enabled"):
        return {"skipped": True, "reason": "disabled or not configured"}

    cfg = normalize_ftp_config(cfg)

    remote_dir = cfg.get("remote_dir") or "/"
    file_pattern = cfg.get("file_pattern") or "*.csv"

    total_upserted = 0
    errors = []
    matched = []
    client = None
    proto = None

    try:
        client, proto = _make_client(cfg)

        if proto == "sftp":
            remote_files = client.listdir(remote_dir)
        else:
            client.cwd(remote_dir)
            remote_files = client.nlst()

        log.info("FTP remote_dir=%s files=%s", remote_dir, remote_files)

        matched = [
            f for f in remote_files
            if fnmatch.fnmatch(os.path.basename(f), file_pattern)
        ]

        log.info("FTP matched csv files=%s", matched)

        with tempfile.TemporaryDirectory() as tmpdir:
            for rpath in matched:
                fname = os.path.basename(rpath)
                local_fp = os.path.join(tmpdir, fname)

                try:
                    if proto == "sftp":
                        remote_path = f"{remote_dir.rstrip('/')}/{fname}"
                        client.get(remote_path, local_fp)
                    else:
                        with open(local_fp, "wb") as fh:
                            client.retrbinary(f"RETR {fname}", fh.write)

                    from services.csv_service import _ingest_file

                    r = _ingest_file(
                        local_fp,
                        cfg.get("delimiter", ","),
                        cfg.get("encoding", "utf-8"),
                        cfg.get("plant_col", "plant"),
                        cfg.get("dept_col", "department"),
                        cfg.get("machine_col", "machine"),
                        int(cfg.get("skip_rows", 0)),
                        source="ftp",
                    )

                    log.info("CSV ingest result for %s: %s", fname, r)

                    if not isinstance(r, dict):
                        errors.append(
                            f"{fname}: _ingest_file returned {type(r).__name__}: {r}"
                        )
                        continue

                    count = (
                        r.get("upserted")
                        or r.get("inserted")
                        or r.get("rows_inserted")
                        or r.get("telemetry_inserted")
                        or r.get("processed")
                        or 0
                    )

                    total_upserted += int(count)
                    errors.extend(r.get("errors", []))

                except Exception as fe:
                    errors.append(f"{fname}: {fe}")

    except Exception as e:
        log.error("ftp_service sync failed: %s", e)
        return {
            "fetched": 0,
            "upserted": 0,
            "files": 0,
            "errors": [str(e)],
        }

    finally:
        if client:
            try:
                if proto == "sftp":
                    client.close()
                else:
                    client.quit()
            except Exception:
                pass

    if total_upserted > 0:
        try:
            from services.exception_service import run_llm_analysis
            run_llm_analysis(source="ftp")
        except Exception as e:
            log.error("ftp_service: LLM analysis failed: %s", e)

    return {
        "fetched": len(matched),
        "upserted": total_upserted,
        "files": len(matched),
        "matched_files": matched,
        "errors": errors[:10],
    }

# def normalize_ftp_config(config: dict) -> dict:
#     base_url = config.get("base_url") or ""

#     host = config.get("host")
#     port = config.get("port") or 21

#     if not host and base_url:
#         if ":" in base_url:
#             host, port_text = base_url.rsplit(":", 1)
#             port = int(port_text or 21)
#         else:
#             host = base_url

#     password = (
#         config.get("password")
#         or config.get("password_enc")
#         or config.get("password_encrypted")
#         or config.get("secret")
#         or get_secret("ftp", "password")
#         or ""
#     )

#     folder = (
#         config.get("folder")
#         or config.get("remote_dir")
#         or config.get("project_or_table")
#         or config.get("folder_path")
#         or "/"
#     )

#     return {
#         **config,
#         "host": host,
#         "port": int(port or 21),
#         "username": config.get("username"),
#         "password": password,
#         "remote_dir": folder,
#         "folder": folder,
#     }
