"""
utils/responses.py
Uniform JSON response helpers for every controller.
Shape: { "ok": bool, "data": ..., "message": str, "code": int }
"""
from flask import jsonify


def _resp(data, message: str, code: int, ok: bool):
    return jsonify({"ok": ok, "data": data, "message": message, "code": code}), code


def ok(data=None, message: str = "ok"):
    return _resp(data, message, 200, True)


def created(data=None, message: str = "created"):
    return _resp(data, message, 201, True)


def fail(message: str = "bad request", code: int = 400):
    return _resp(None, message, code, False)


def not_found(message: str = "not found"):
    return _resp(None, message, 404, False)


def unauthorized(message: str = "unauthorized"):
    return _resp(None, message, 401, False)


def forbidden(message: str = "forbidden"):
    return _resp(None, message, 403, False)


def server_error(message: str = "internal server error"):
    return _resp(None, message, 500, False)
