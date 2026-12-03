"""
services/chromadb_service.py
ChromaDB wrapper for RAG document ingestion and retrieval.
"""
import os
import re
from utils.logger import get_logger

log = get_logger("chromadb_service")

_CHROMA_PATH = os.getenv("CHROMADB_PATH", "./chromadb_store")
_COLLECTION  = "apea_knowledge"
_client      = None
_col         = None

_CHUNK_SIZE    = 800   # characters per chunk
_CHUNK_OVERLAP = 100


def _get_collection():
    global _client, _col
    if _col is None:
        try:
            import chromadb
            _client = chromadb.PersistentClient(path=_CHROMA_PATH)
            _col = _client.get_or_create_collection(
                name=_COLLECTION,
                metadata={"hnsw:space": "cosine"},
            )
        except Exception as e:
            log.error("ChromaDB init failed: %s", e)
            return None
    return _col


def _chunk(text: str) -> list[str]:
    """Split text into overlapping chunks."""
    words   = text.split()
    chunks  = []
    i       = 0
    while i < len(words):
        chunk = " ".join(words[i:i + _CHUNK_SIZE])
        if chunk:
            chunks.append(chunk)
        i += _CHUNK_SIZE - _CHUNK_OVERLAP
    return chunks or [text[:_CHUNK_SIZE]]


def ingest_text(filename: str, text: str, doc_type: str = "sop") -> int:
    """Chunk text and upsert into ChromaDB. Returns number of chunks stored."""
    col = _get_collection()
    if col is None or not text.strip():
        return 0

    chunks = _chunk(text)
    ids    = [f"{filename}::chunk::{i}" for i in range(len(chunks))]
    metas  = [{"filename": filename, "doc_type": doc_type, "chunk_index": i} for i in range(len(chunks))]

    try:
        col.upsert(documents=chunks, ids=ids, metadatas=metas)
        log.info("ingest: filename=%s chunks=%d", filename, len(chunks))
        return len(chunks)
    except Exception as e:
        log.error("ingest failed for %s: %s", filename, e)
        return 0


def retrieve(query: str, k: int = 5) -> list[dict]:
    """Retrieve top-k relevant chunks for a query from both collections."""
    global _client
    if _client is None:
        _get_collection()

    if _client is None or not query.strip():
        return []

    results = []

    # Check apea_knowledge
    try:
        col = _client.get_collection(name=_COLLECTION)
        if col.count() > 0:
            res = col.query(query_texts=[query], n_results=min(k, col.count()))
            docs  = res.get("documents",  [[]])[0]
            metas = res.get("metadatas",  [[]])[0]
            dists = res.get("distances",  [[]])[0]
            for d, m, dist in zip(docs, metas, dists):
                results.append({"text": d, "metadata": m, "score": round(1 - dist, 4)})
    except Exception as e:
        log.error("retrieve from %s failed: %s", _COLLECTION, e)

    # Check csv_uploads
    try:
        col2 = _client.get_collection(name="csv_uploads")
        if col2.count() > 0:
            res = col2.query(query_texts=[query], n_results=min(k, col2.count()))
            docs  = res.get("documents",  [[]])[0]
            metas = res.get("metadatas",  [[]])[0]
            dists = res.get("distances",  [[]])[0]
            for d, m, dist in zip(docs, metas, dists):
                results.append({"text": d, "metadata": m, "score": round(1 - dist, 4)})
    except Exception as e:
        log.error("retrieve from csv_uploads failed: %s", e)

    results.sort(key=lambda x: x["score"], reverse=True)
    return results[:k]


def collection_stats() -> dict:
    col = _get_collection()
    if col is None:
        return {"count": 0, "collection": _COLLECTION}
    try:
        return {"count": col.count(), "collection": _COLLECTION}
    except Exception:
        return {"count": 0, "collection": _COLLECTION}
