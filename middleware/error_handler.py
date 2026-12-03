"""
middleware/error_handler.py — central exception handling.
"""
from werkzeug.exceptions import HTTPException
from utils.responses import fail, server_error
from utils.logger import get_logger

log = get_logger(__name__)


def register_error_handlers(app):
    @app.errorhandler(HTTPException)
    def handle_http(e: HTTPException):
        return fail(e.description or e.name, e.code or 500)

    @app.errorhandler(ValueError)
    def handle_value(e: ValueError):
        log.info("ValueError: %s", e)
        return fail(str(e), 400)

    @app.errorhandler(PermissionError)
    def handle_perm(e: PermissionError):
        return fail(str(e) or "forbidden", 403)

    @app.errorhandler(Exception)
    def handle_unhandled(e: Exception):
        log.exception("Unhandled exception")
        return server_error("Internal server error")
