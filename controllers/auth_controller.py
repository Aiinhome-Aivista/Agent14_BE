"""
controllers/auth_controller.py
Login / refresh / me / register.
"""
import bcrypt
from flask import request, g

from database.db_connection import query
from services.jwt_service import create_access_token, create_refresh_token, decode_token
from utils.responses import ok, created, fail, unauthorized
from utils.validators import require_fields, is_email
from utils.logger import get_logger

log = get_logger(__name__)


def _audit(user_id: int | None, action: str, entity: str, entity_id, payload: dict | None = None):
    try:
        import json
        query(
            "INSERT INTO audit_logs (user_id, action, entity, entity_id, payload, ip_addr) "
            "VALUES (%s,%s,%s,%s,%s,%s)",
            (user_id, action, entity, str(entity_id) if entity_id else None,
             json.dumps(payload or {}), request.remote_addr or ""),
            commit=True,
        )
    except Exception:
        log.exception("audit log failed")


def login():
    data = request.get_json(silent=True) or {}
    missing = require_fields(data, ["email", "password"])
    if missing:
        return fail(f"Missing fields: {missing}", 400)

    email = (data["email"] or "").strip().lower()
    password = data["password"]
    if not is_email(email):
        return fail("Invalid email format", 400)

    row = query(
        "SELECT u.id, u.email, u.full_name, u.password_hash, u.is_active, r.name AS role "
        "FROM users u JOIN roles r ON r.id = u.role_id "
        "WHERE u.email = %s LIMIT 1",
        (email,), fetchone=True,
    )
    if not row:
        return unauthorized("Invalid credentials")
    if not row["is_active"]:
        return unauthorized("Account disabled")

    try:
        ok_pw = bcrypt.checkpw(password.encode("utf-8"), row["password_hash"].encode("utf-8"))
    except Exception:
        ok_pw = False
    if not ok_pw:
        return unauthorized("Invalid credentials")

    access = create_access_token(row["id"], row["role"], row["email"])
    refresh = create_refresh_token(row["id"])
    query("UPDATE users SET last_login_at=NOW() WHERE id=%s", (row["id"],), commit=True)
    _audit(row["id"], "login", "user", row["id"])

    return ok({
        "access_token": access,
        "refresh_token": refresh,
        "token_type": "Bearer",
        "user": {
            "id": row["id"], "email": row["email"],
            "full_name": row["full_name"], "role": row["role"],
        },
    }, "login successful")


def refresh():
    data = request.get_json(silent=True) or {}
    rt = data.get("refresh_token") or ""
    if not rt:
        return fail("refresh_token required", 400)
    try:
        payload = decode_token(rt)
        if payload.get("type") != "refresh":
            return unauthorized("Not a refresh token")
        user_id = int(payload["sub"])
    except Exception:
        return unauthorized("Invalid or expired refresh token")

    row = query(
        "SELECT u.id, u.email, r.name AS role FROM users u JOIN roles r ON r.id=u.role_id "
        "WHERE u.id=%s AND u.is_active=1", (user_id,), fetchone=True,
    )
    if not row:
        return unauthorized("User not found / inactive")

    access = create_access_token(row["id"], row["role"], row["email"])
    return ok({"access_token": access, "token_type": "Bearer"})


def me():
    user = g.current_user
    row = query(
        "SELECT u.id, u.email, u.full_name, u.is_active, u.last_login_at, r.name AS role "
        "FROM users u JOIN roles r ON r.id=u.role_id WHERE u.id=%s",
        (user["id"],), fetchone=True,
    )
    if not row:
        return unauthorized()
    return ok(row)


def register():
    """Admin-only user creation."""
    data = request.get_json(silent=True) or {}
    missing = require_fields(data, ["email", "password", "full_name", "role"])
    if missing:
        return fail(f"Missing fields: {missing}", 400)
    email = data["email"].strip().lower()
    if not is_email(email):
        return fail("Invalid email", 400)
    if len(data["password"]) < 8:
        return fail("Password must be at least 8 characters", 400)

    role_row = query("SELECT id FROM roles WHERE name=%s", (data["role"],), fetchone=True)
    if not role_row:
        return fail("Unknown role", 400)

    pw_hash = bcrypt.hashpw(data["password"].encode("utf-8"), bcrypt.gensalt(12)).decode()
    try:
        res = query(
            "INSERT INTO users (email, full_name, password_hash, role_id, is_active) "
            "VALUES (%s,%s,%s,%s,1)",
            (email, data["full_name"], pw_hash, role_row["id"]),
            commit=True,
        )
    except Exception as e:
        if "Duplicate" in str(e):
            return fail("Email already exists", 409)
        raise

    _audit(g.current_user["id"], "user.create", "user", res["lastrowid"], {"email": email})
    return created({"id": res["lastrowid"], "email": email}, "User created")


def logout():
    """JWT is stateless — clients should drop the tokens. We log the action."""
    user = getattr(g, "current_user", None)
    if user:
        _audit(user["id"], "logout", "user", user["id"])
    return ok(None, "logged out")
