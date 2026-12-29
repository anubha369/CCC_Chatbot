import json
from pathlib import Path

from backend.config import settings
from backend.rag.embeddings import embed_texts

SUPPORTED_EXTENSIONS = {".txt", ".md", ".json", ".pdf"}


def read_document_text(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in {".txt", ".md"}:
        return path.read_text(encoding="utf-8", errors="ignore")
    if suffix == ".json":
        data = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
        return json.dumps(data, indent=2, ensure_ascii=False)
    if suffix == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError as exc:
            raise RuntimeError(
                "PDF ingestion requires pypdf. Add it with `uv add pypdf`."
            ) from exc
        reader = PdfReader(str(path))
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    return ""


def chunk_text(text: str, chunk_size: int = 800, overlap: int = 120) -> list[str]:
    normalized = " ".join(text.split())
    if not normalized:
        return []
    if len(normalized) <= chunk_size:
        return [normalized]

    chunks: list[str] = []
    start = 0
    while start < len(normalized):
        end = start + chunk_size
        chunks.append(normalized[start:end].strip())
        if end >= len(normalized):
            break
        start = max(end - overlap, start + 1)
    return chunks


def ingest_documents(
    docs_dir: Path = settings.society_docs_dir,
    index_path: Path = settings.rag_index_path,
) -> dict[str, int | str]:
    docs_dir.mkdir(parents=True, exist_ok=True)
    files = sorted(
        p
        for p in docs_dir.rglob("*")
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS
    )

    chunks: list[dict] = []
    skipped_files = 0
    for file_path in files:
        try:
            raw_text = read_document_text(file_path)
        except Exception as exc:
            print(f"Skipping {file_path.name}: {exc}")
            skipped_files += 1
            continue

        rel_source = str(file_path.relative_to(docs_dir))
        for idx, chunk in enumerate(chunk_text(raw_text)):
            chunks.append(
                {
                    "id": f"{rel_source}::{idx}",
                    "source": rel_source,
                    "chunk_index": idx,
                    "text": chunk,
                    "embedding": None,
                }
            )

    vectors = embed_texts([c["text"] for c in chunks]) if chunks else None
    mode = "gemini" if vectors is not None else "keyword"
    if vectors is not None:
        for chunk, vec in zip(chunks, vectors):
            chunk["embedding"] = vec

    payload = {
        "mode": mode,
        "embedding_model": settings.gemini_embedding_model if mode == "gemini" else None,
        "chunks": chunks,
    }
    index_path.parent.mkdir(parents=True, exist_ok=True)
    index_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    return {
        "files_found": len(files),
        "files_skipped": skipped_files,
        "chunks_indexed": len(chunks),
        "mode": mode,
    }


def main() -> None:
    stats = ingest_documents()
    print(f"RAG ingestion complete ({settings.rag_index_path}):")
    for key, value in stats.items():
        print(f"  {key}: {value}")


if __name__ == "__main__":
    main()
