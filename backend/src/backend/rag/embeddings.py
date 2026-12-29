import math
import re
from collections import Counter

from backend.config import settings

STOP_WORDS = {
    "a", "an", "the", "is", "are", "was", "were", "in", "on", "at", "of",
    "to", "for", "and", "or", "by", "with", "about", "what", "who", "how",
    "where", "when", "why", "does", "do", "can", "tell", "me", "give", "ccc",
}


def _stem(token: str) -> str:
    for suffix in ("ment", "tion", "ings", "ing", "ed", "es", "s"):
        if len(token) > len(suffix) + 3 and token.endswith(suffix):
            return token[: -len(suffix)]
    return token


def tokenize(text: str) -> list[str]:
    tokens = re.findall(r"[a-z0-9]+", text.lower())
    return [_stem(tok) for tok in tokens if tok not in STOP_WORDS and len(tok) > 1]


def keyword_similarity(query: str, document: str) -> float:
    q_counts = Counter(tokenize(query))
    d_counts = Counter(tokenize(document))
    if not q_counts or not d_counts:
        return 0.0

    common = set(q_counts) & set(d_counts)
    dot = sum(q_counts[tok] * d_counts[tok] for tok in common)
    q_norm = math.sqrt(sum(v * v for v in q_counts.values()))
    d_norm = math.sqrt(sum(v * v for v in d_counts.values()))
    return dot / (q_norm * d_norm) if q_norm and d_norm else 0.0


def cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    if len(vec_a) != len(vec_b) or not vec_a:
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    return dot / (norm_a * norm_b) if norm_a and norm_b else 0.0


def _get_gemini_embeddings():
    from langchain_google_genai import GoogleGenerativeAIEmbeddings

    return GoogleGenerativeAIEmbeddings(
        model=settings.gemini_embedding_model,
        google_api_key=settings.google_api_key,
    )


def embed_texts(texts: list[str]) -> list[list[float]] | None:
    if not texts or not settings.llm_configured:
        return None
    try:
        model = _get_gemini_embeddings()
        return model.embed_documents(texts)
    except Exception:
        return None


def embed_query(text: str) -> list[float] | None:
    if not text.strip() or not settings.llm_configured:
        return None
    try:
        model = _get_gemini_embeddings()
        return model.embed_query(text)
    except Exception:
        return None
