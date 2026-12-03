"""
utils/logger.py
Structured logger with optional JSON output and correlation-ID threading.
"""
import logging
import os
import json
import threading

_LOG_LEVEL   = os.getenv("LOG_LEVEL", "INFO").upper()
_LOG_JSON    = os.getenv("LOG_JSON", "false").lower() == "true"
_cid_local   = threading.local()


def set_correlation_id(cid: str):
    _cid_local.value = cid


def get_correlation_id() -> str:
    return getattr(_cid_local, "value", "-")


class _JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        extra = getattr(record, "__dict__", {})
        payload = {
            "ts":      self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
            "level":   record.levelname,
            "logger":  record.name,
            "msg":     record.getMessage(),
            "cid":     get_correlation_id(),
        }
        for k in ("method", "path", "status", "duration_ms"):
            if k in extra:
                payload[k] = extra[k]
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload)


def get_logger(name: str) -> logging.Logger:
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler()
        if _LOG_JSON:
            handler.setFormatter(_JsonFormatter())
        else:
            handler.setFormatter(logging.Formatter(
                "%(asctime)s [%(levelname)s] %(name)s — %(message)s"
            ))
        logger.addHandler(handler)
    logger.setLevel(getattr(logging, _LOG_LEVEL, logging.INFO))
    logger.propagate = False
    return logger
