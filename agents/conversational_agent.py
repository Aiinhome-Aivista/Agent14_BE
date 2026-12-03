"""
agents/conversational_agent.py
RAG-grounded conversational agent backing the chatbot UI.
"""
import json
from database.db_connection import query
from services.llm_service import chat as llm_chat
from services.chromadb_service import retrieve
from utils.logger import get_logger

log = get_logger(__name__)


SYSTEM_PROMPT = (
    "You are APEA, an Autonomous Production Exception Agent assistant. "
    "Answer concisely and ground every claim in the provided context (which may include SOPs, playbooks, CSV data, or tickets). "
    "If the answer is not in the context, say so plainly. "
    "Always cite the source filename or context type in square brackets, e.g. [boiler_sop.pdf] or [csv_data]."
)


def _store(session_id: str, user_id: int | None, role: str,
           content: str, citations: list | None = None):
    query(
        "INSERT INTO ai_conversations (user_id, session_id, role, content, citations) "
        "VALUES (%s,%s,%s,%s,%s)",
        (user_id, session_id, role, content,
         json.dumps(citations or [], default=str)),
        commit=True,
    )


def _history(session_id: str, limit: int = 12) -> list[dict]:
    rows = query(
        "SELECT role, content FROM ai_conversations WHERE session_id=%s "
        "ORDER BY id DESC LIMIT %s", (session_id, limit),
    )
    return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]


def respond(session_id: str, user_id: int | None, user_message: str) -> dict:
    # 1) Retrieve relevant SOPs
    hits = retrieve(user_message, k=4)
    context = "\n\n".join(
        f"[{h['metadata'].get('filename','doc')}]\n{h['text']}" for h in hits
    ) or "(no indexed SOPs)"

    # 2) Compose messages with bounded history
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    messages += _history(session_id)
    messages.append({"role": "user",
                     "content": f"Reference context:\n{context}\n\nQuestion: {user_message}"})

    reply = llm_chat(messages, temperature=0.2, max_tokens=700)
    citations = [{"filename": h["metadata"].get("filename") or h["metadata"].get("type") or "context",
                  "score": h["score"]} for h in hits]

    # 3) Persist
    _store(session_id, user_id, "user", user_message)
    _store(session_id, user_id, "assistant", reply, citations)

    return {"reply": reply, "citations": citations}
