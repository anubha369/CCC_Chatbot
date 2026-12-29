import json
from pathlib import Path

from backend.config import settings
from backend.rag.embeddings import cosine_similarity, embed_query, keyword_similarity


def load_index(index_path: Path = settings.rag_index_path) -> dict:
    if not index_path.exists():
        return {"mode": "keyword", "chunks": []}
    try:
        return json.loads(index_path.read_text(encoding="utf-8"))
    except Exception:
        return {"mode": "keyword", "chunks": []}


def count_indexed_chunks(index_path: Path = settings.rag_index_path) -> int:
    return len(load_index(index_path).get("chunks", []))


def retrieve_context(
    query: str,
    top_k: int = 4,
    min_score: float = 0.05,
    index_path: Path = settings.rag_index_path,
) -> list[dict]:
    index = load_index(index_path)
    chunks = index.get("chunks", [])
    if not chunks or not query.strip():
        return []

    query_vec = None
    if index.get("mode") == "gemini" and settings.llm_configured:
        query_vec = embed_query(query)

    scored: list[tuple[float, dict]] = []
    for chunk in chunks:
        chunk_vec = chunk.get("embedding")
        if query_vec is not None and chunk_vec:
            score = cosine_similarity(query_vec, chunk_vec)
        else:
            score = keyword_similarity(query, chunk.get("text", ""))
        if score >= min_score:
            scored.append(
                (
                    score,
                    {
                        "source": chunk.get("source", "unknown"),
                        "text": chunk.get("text", ""),
                        "score": round(score, 4),
                    },
                )
            )

    scored.sort(key=lambda item: item[0], reverse=True)
    return [item[1] for item in scored[:top_k]]
