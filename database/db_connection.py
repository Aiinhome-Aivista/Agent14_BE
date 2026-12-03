"""
database/db_connection.py
MySQL connection helper. Follows the sample provided in the folder-structure
spec verbatim, with a small `query()` helper layered on top so controllers
don't have to repeat boilerplate.
"""
import os
import mysql.connector
from mysql.connector import pooling
from dotenv import load_dotenv

load_dotenv()

_POOL = None


def _get_pool() -> pooling.MySQLConnectionPool:
    global _POOL
    if _POOL is None:
        _POOL = pooling.MySQLConnectionPool(
            pool_name="apea_pool",
            pool_size=int(os.getenv("MYSQL_POOL_SIZE", "10")),
            pool_reset_session=True,
            host=os.getenv("MYSQL_HOST", "localhost"),
            port=int(os.getenv("MYSQL_PORT", "3306")),
            user=os.getenv("MYSQL_USER", "root"),
            password=os.getenv("MYSQL_PASSWORD", ""),
            database=os.getenv("MYSQL_NAME", "apea_db1"),
            autocommit=False,
            charset="utf8mb4",
        )
    return _POOL



def get_db_connection():
    return mysql.connector.connect(
        host=os.getenv("MYSQL_HOST", "localhost"),
        user=os.getenv("MYSQL_USER", "root"),
        password=os.getenv("MYSQL_PASSWORD", ""),
        database=os.getenv("MYSQL_DATABASE", "apea_db1"),
        autocommit=True,
        connection_timeout=30,
        use_pure=True
    )


def query(sql: str, params: tuple | list | dict | None = None,
          fetchone: bool = False, commit: bool = False):
    """
    Convenience helper:
      - SELECTs return list[dict] (or single dict when fetchone=True)
      - INSERT/UPDATE/DELETE with commit=True returns lastrowid / rowcount
    """
    conn = get_db_connection()
    try:
        cur = conn.cursor(dictionary=True)
        cur.execute(sql, params or ())
        if commit:
            conn.commit()
            result = {"lastrowid": cur.lastrowid, "rowcount": cur.rowcount}
        else:
            result = cur.fetchone() if fetchone else cur.fetchall()
        cur.close()
        return result
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def execute_many(sql: str, seq_of_params: list) -> int:
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.executemany(sql, seq_of_params)
        conn.commit()
        rc = cur.rowcount
        cur.close()
        return rc
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
