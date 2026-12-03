"""
middleware/auth_middleware.py — JWT auth + RBAC decorators.

Usage:
    @app.route('/api/v1/protected', methods=['GET'])
    @require_auth
    def view():
        user = g.current_user
        ...

    @app.route('/api/v1/admin-only', methods=['POST'])
    @require_auth
    @require_role('admin')
    def admin_view():
        ...
"""
from functools import wraps
from flask import request, g

from services.jwt_service import decode_token
from utils.responses import unauthorized, forbidden
from utils.logger import get_logger

log = get_logger(__name__)


def _extract_token() -> str | None:
    auth = request.headers.get("Authorization", "")
    if auth.lower().startswith("bearer "):
        return auth.split(" ", 1)[1].strip()
    # also accept ?token= for SSE/WebSocket clients
    return request.args.get("token")


def require_auth(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        token = _extract_token()
        if not token:
            return unauthorized("Missing Authorization header")
        try:
            payload = decode_token(token)
            if payload.get("type") != "access":
                return unauthorized("Invalid token type")
        except Exception as e:
            log.info("JWT decode failed: %s", e)
            return unauthorized("Invalid or expired token")

        g.current_user = {
            "id": int(payload["sub"]),
            "role": payload.get("role", "viewer"),
            "email": payload.get("email", ""),
        }
        return fn(*args, **kwargs)
    return wrapper


def require_role(*roles: str):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            user = getattr(g, "current_user", None)
            if not user:
                return unauthorized()
            if user["role"] not in roles and user["role"] != "admin":
                return forbidden(f"requires one of: {','.join(roles)}")
            return fn(*args, **kwargs)
        return wrapper
    return decorator
