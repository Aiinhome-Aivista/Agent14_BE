"""
utils/validators.py
Lightweight validation helpers used across controllers.
"""
import re

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def require_fields(data: dict, fields: list[str]) -> list[str]:
    """Return list of field names that are missing or empty."""
    return [f for f in fields if not data.get(f)]


def is_email(value: str) -> bool:
    return bool(_EMAIL_RE.match(value or ""))


def clamp_int(value, default: int, minimum: int = 0, maximum: int = 2**31) -> int:
    """Coerce value to int, clamp to [minimum, maximum], fallback to default."""
    try:
        v = int(value)
        return max(minimum, min(maximum, v))
    except (TypeError, ValueError):
        return default


def safe_str(value, max_len: int = 255) -> str:
    """Convert to string and truncate."""
    if value is None:
        return ""
    return str(value)[:max_len]
