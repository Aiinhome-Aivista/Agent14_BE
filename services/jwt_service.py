"""
services/jwt_service.py
JWT creation and decoding using PyJWT.
"""
import os
from datetime import datetime, timedelta, UTC
import jwt

_SECRET    = os.getenv("JWT_SECRET", "change_me_super_secret_32_chars!!")
_ALGORITHM = os.getenv("JWT_ALGORITHM", "HS256")
_ACCESS_H  = int(os.getenv("JWT_EXPIRY_HOURS", "12"))
_REFRESH_D = int(os.getenv("JWT_REFRESH_EXPIRY_DAYS", "7"))


def create_access_token(user_id: int, role: str, email: str) -> str:
    payload = {
        "sub":   str(user_id),
        "role":  role,
        "email": email,
        "type":  "access",
        "iat":   datetime.now(UTC),
        "exp":   datetime.now(UTC) + timedelta(hours=_ACCESS_H),
    }
    return jwt.encode(payload, _SECRET, algorithm=_ALGORITHM)


def create_refresh_token(user_id: int) -> str:
    payload = {
        "sub":  str(user_id),
        "type": "refresh",
        "iat":  datetime.now(UTC),
        "exp":  datetime.now(UTC) + timedelta(days=_REFRESH_D),
    }
    return jwt.encode(payload, _SECRET, algorithm=_ALGORITHM)


def decode_token(token: str) -> dict:
    return jwt.decode(token, _SECRET, algorithms=[_ALGORITHM])
