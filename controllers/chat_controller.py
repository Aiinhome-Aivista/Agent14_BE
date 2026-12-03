"""
controllers/chat_controller.py
Chatbot endpoint + session history.
"""
import uuid
from flask import request, g, Response, stream_with_context

from database.db_connection import query
from agents.conversational_agent import respond
from utils.responses import ok, fail
from utils.validators import require_fields, clamp_int


def send():
    data = request.get_json(silent=True) or {}
    missing = require_fields(data, ["message"])
    if missing:
        return fail(f"Missing fields: {missing}", 400)
    session_id = data.get("session_id") or uuid.uuid4().hex
    out = respond(session_id, g.current_user["id"], data["message"])
    return ok({"session_id": session_id, **out})


def history(session_id: str):
    limit = clamp_int(request.args.get("limit"), 50, 1, 200)
    rows = query("SELECT id, role, content, citations, created_at "
                 "FROM ai_conversations WHERE session_id=%s "
                 "ORDER BY id ASC LIMIT %s", (session_id, limit))
    return ok({"session_id": session_id, "messages": rows})


def stream():
    """Server-Sent Events stream — emits assistant tokens.
    For brevity we send the response in a single chunk; the SSE framing is
    in place so the frontend EventSource works."""
    data = request.args
    message = data.get("message", "").strip()
    session_id = data.get("session_id") or uuid.uuid4().hex
    if not message:
        return fail("message required", 400)

    user_id = g.current_user["id"]

    def gen():
        yield f"event: session\ndata: {session_id}\n\n"
        out = respond(session_id, user_id, message)
        # Stream the reply in fixed-size chunks for visual smoothness
        text = out["reply"]
        for i in range(0, len(text), 60):
            chunk = text[i:i + 60].replace("\n", " ")
            yield f"event: token\ndata: {chunk}\n\n"
        import json
        yield f"event: citations\ndata: {json.dumps(out['citations'])}\n\n"
        yield "event: done\ndata: end\n\n"

    return Response(stream_with_context(gen()),
                    mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache",
                             "X-Accel-Buffering": "no"})
