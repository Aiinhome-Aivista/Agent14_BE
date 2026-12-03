"""
controllers/rag_controller.py
Document upload (PDF/TXT/MD/DOCX) + retrieval endpoints.
"""
import os
from io import BytesIO
from flask import request, g

from database.db_connection import query
from services.chromadb_service import ingest_text, retrieve, collection_stats
from utils.responses import ok, fail
from utils.validators import clamp_int

UPLOAD_DIR = "./uploads_docs"
os.makedirs(UPLOAD_DIR, exist_ok=True)
ALLOWED_EXT = {".txt", ".md", ".pdf", ".docx"}


def _read_pdf(b: bytes) -> str:
    try:
        from pypdf import PdfReader  # type: ignore
    except ImportError:
        try:
            from PyPDF2 import PdfReader  # type: ignore
        except ImportError:
            return ""
    try:
        r = PdfReader(BytesIO(b))
        return "\n".join((page.extract_text() or "") for page in r.pages)
    except Exception:
        return ""


def _read_docx(b: bytes) -> str:
    try:
        from docx import Document
        d = Document(BytesIO(b))
        return "\n".join(p.text for p in d.paragraphs)
    except Exception:
        return ""


def upload():
    f = request.files.get("file")
    if not f or not f.filename:
        return fail("No file uploaded (form field 'file')", 400)
    ext = os.path.splitext(f.filename)[1].lower()
    if ext not in ALLOWED_EXT:
        return fail(f"Unsupported file type {ext}. Allowed: {sorted(ALLOWED_EXT)}", 400)
    raw = f.read()
    save_path = os.path.join(UPLOAD_DIR, f.filename)
    with open(save_path, "wb") as fh:
        fh.write(raw)

    if ext == ".txt" or ext == ".md":
        text = raw.decode("utf-8", errors="ignore")
    elif ext == ".pdf":
        text = _read_pdf(raw)
    elif ext == ".docx":
        text = _read_docx(raw)
    else:
        text = ""

    doc_type = request.form.get("doc_type", "sop")
    chunks = ingest_text(f.filename, text, doc_type=doc_type)

    res = query(
        "INSERT INTO uploaded_documents (filename, doc_type, chroma_collection, chunk_count, "
        "uploaded_by, status) VALUES (%s,%s,%s,%s,%s,%s)",
        (f.filename, doc_type, "apea_knowledge", chunks,
         g.current_user["id"], "indexed" if chunks else "failed"),
        commit=True,
    )
    return ok({"id": res["lastrowid"], "filename": f.filename,
               "chunks": chunks, "doc_type": doc_type})


def search():
    data = request.get_json(silent=True) or {}
    q = (data.get("query") or "").strip()
    if not q:
        return fail("query required", 400)
    k = clamp_int(data.get("k"), 5, 1, 20)
    return ok({"query": q, "results": retrieve(q, k)})


def list_docs():
    limit = clamp_int(request.args.get("limit"), 50, 1, 500)
    rows = query("SELECT id, filename, doc_type, chunk_count, status, created_at "
                 "FROM uploaded_documents ORDER BY id DESC LIMIT %s", (limit,))
    return ok({"documents": rows, "stats": collection_stats()})

def search():
    data = request.get_json(silent=True) or {}
    q = (data.get("query") or "").strip()
    if not q:
        return fail("query required", 400)
    k = clamp_int(data.get("k"), 5, 1, 20)
    return ok({"query": q, "results": retrieve(q, k)})


def list_docs():
    limit = clamp_int(request.args.get("limit"), 50, 1, 500)
    rows = query("SELECT id, filename, doc_type, chunk_count, status, created_at "
                 "FROM uploaded_documents ORDER BY id DESC LIMIT %s", (limit,))
    return ok({"documents": rows, "stats": collection_stats()})
