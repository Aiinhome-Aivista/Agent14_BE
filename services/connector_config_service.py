"""
services/connector_config_service.py
Read/write connector_configs. Encrypts passwords with Fernet.
"""

import os
from database.db_connection import get_db_connection, query
from utils.logger import get_logger

log = get_logger("connector_config_service")
_KEY = os.getenv("CONNECTOR_ENCRYPTION_KEY", "").encode()


def _fernet():
    if not _KEY:
        return None
    try:
        from cryptography.fernet import Fernet
        return Fernet(_KEY)
    except Exception:
        return None


def _encrypt(plaintext: str) -> str:
    f = _fernet()
    if not f or not plaintext:
        return plaintext or ""
    return f.encrypt(plaintext.encode()).decode()


def _decrypt(ciphertext: str) -> str:
    f = _fernet()
    if not f or not ciphertext:
        return ciphertext or ""
    try:
        return f.decrypt(ciphertext.encode()).decode()
    except Exception:
        return ciphertext or ""


def _table_columns(table_name: str) -> set[str]:
    """
    Reads real DB columns so we never insert unknown fields like host/file_pattern/remote_dir.
    """
    conn = get_db_connection()
    cur = conn.cursor(dictionary=True)
    cur.execute(f"SHOW COLUMNS FROM {table_name}")
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return {r["Field"] for r in rows}


def _filter_existing_columns(fields: dict, table_name: str = "connector_configs") -> dict:
    cols = _table_columns(table_name)
    return {k: v for k, v in fields.items() if k in cols}

def _connector_column() -> str:
    cols = _table_columns("connector_configs")

    if "connector" in cols:
        return "connector"

    if "name" in cols:
        return "name"

    if "type" in cols:
        return "type"

    if "connector_name" in cols:
        return "connector_name"

    raise Exception(
        "connector_configs table has no connector/name/type/connector_name column. "
        "Run SHOW COLUMNS FROM connector_configs and check DB_NAME."
    )
def get_config(name: str) -> dict | None:
    # Your connector_configs table uses `name`, not `connector`
    row = query(
        "SELECT * FROM connector_configs WHERE name=%s",
        (name,),
        fetchone=True
    )
    return dict(row) if row else None
def get_secret(name: str, field: str = "password") -> str:
    cols = _table_columns("connector_configs")

    password_col = None
    for c in ["password_enc", "password_encrypted", "password", "secret"]:
        if c in cols:
            password_col = c
            break

    if not password_col:
        return ""

    row = query(
        f"SELECT {password_col} FROM connector_configs WHERE name=%s",
        (name,),
        fetchone=True
    )

    if not row:
        return ""

    return _decrypt(row.get(password_col, ""))
def _prepare_ftp_fields(fields: dict) -> dict:
    """
    Supports both DB schemas:

    Old schema:
        connector, base_url, project_or_table

    New schema:
        name, host, port, remote_dir
    """

    fields = dict(fields)
    cols = _table_columns("connector_configs")

    host = fields.get("host")
    port = int(fields.get("port") or 21)
    folder = (
        fields.get("folder")
        or fields.get("remote_dir")
        or fields.get("project_or_table")
        or "/"
    )

    # Save host/port based on actual table columns
    if "host" in cols:
        fields["host"] = host

    if "port" in cols:
        fields["port"] = port

    if "base_url" in cols and host:
        fields["base_url"] = f"{host}:{port}"

    # Save folder based on actual table columns
    if "remote_dir" in cols:
        fields["remote_dir"] = folder

    if "project_or_table" in cols:
        fields["project_or_table"] = folder

    # Defaults for your current schema
    if "protocol" in cols:
        fields["protocol"] = fields.get("protocol") or "ftp"

    if "connector_type" in cols:
        fields["connector_type"] = fields.get("connector_type") or "csv"

    if "file_pattern" in cols:
        fields["file_pattern"] = fields.get("file_pattern") or "*.csv"

    if "encoding" in cols:
        fields["encoding"] = fields.get("encoding") or "utf-8"

    if "plant_col" in cols:
        fields["plant_col"] = fields.get("plant_col") or "plant"

    if "dept_col" in cols:
        fields["dept_col"] = fields.get("dept_col") or "department"

    if "machine_col" in cols:
        fields["machine_col"] = fields.get("machine_col") or "machine"

    if "skip_rows" in cols:
        fields["skip_rows"] = int(fields.get("skip_rows") or 0)

    if "enabled" in cols:
        fields["enabled"] = 1 if fields.get("enabled") in [True, "true", "True", 1, "1"] else 0

    if "sync_interval" in cols:
        fields["sync_interval"] = int(fields.get("sync_interval") or 60)

    # Password column
    if "password" in fields:
        raw_password = fields.pop("password")

        if "password_enc" in cols:
            fields["password_enc"] = _encrypt(raw_password)
        elif "password_encrypted" in cols:
            fields["password_encrypted"] = _encrypt(raw_password)
        elif "secret" in cols:
            fields["secret"] = _encrypt(raw_password)

    # Remove only keys that are NOT in your DB
    fields = {k: v for k, v in fields.items() if k in cols}

    return fields

def upsert_config(name: str, fields: dict, user_id: int | None = None) -> dict:
    name = name.lower().strip()

    if not fields:
        fields = {}

    if name == "ftp":
        fields = _prepare_ftp_fields(fields)
    else:
        fields = dict(fields)
        if "password" in fields:
            fields["password_enc"] = _encrypt(fields.pop("password"))

    raw_pw = fields.pop("_raw_password", None)
    if raw_pw:
        fields["password_enc"] = _encrypt(raw_pw)

    # keep only actual DB columns
    fields = _filter_existing_columns(fields, "connector_configs")

    existing = get_config(name)
    connector_col = "name"
   

    if existing:
        # fields.pop("connector", None)
        fields.pop("name", None)
        fields.pop("type", None)
        fields.pop("connector_name", None)
        fields.pop(connector_col, None)

        if "updated_by" in _table_columns("connector_configs"):
            fields["updated_by"] = user_id

        if not fields:
            cfg = get_config(name)
            if cfg and "password_enc" in cfg:
                cfg.pop("password_enc", None)
            return cfg

        set_clause = ", ".join(f"{k}=%s" for k in fields.keys())
        vals = list(fields.values())
        vals.append(name)
        query(
    f"UPDATE connector_configs SET {set_clause} WHERE name=%s",
    tuple(vals),
    commit=True
)

    else:
        fields["name"] = name

        cols_available = _table_columns("connector_configs")
        if "updated_by" in cols_available:
            fields["updated_by"] = user_id

        fields = _filter_existing_columns(fields, "connector_configs")

        cols = ", ".join(fields.keys())
        placeholders = ", ".join(["%s"] * len(fields))

        query(
            f"INSERT INTO connector_configs ({cols}) VALUES ({placeholders})",
            tuple(fields.values()),
            commit=True
        )

    cfg = get_config(name)
    if cfg and "password_enc" in cfg:
        cfg.pop("password_enc", None)

    return cfg


def save_ftp_config(payload: dict):
    """
    Optional direct FTP saver.
    Your controller currently uses upsert_config(), so this may not be called.
    Kept safe and aligned with existing DB columns.
    """
    return upsert_config("ftp", payload)