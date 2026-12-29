# CCC Chatbot Backend

See the root [README.md](../README.md) for full setup and project overview.

## Common Commands

```bash
uv sync
uv run python -m backend.database.init_db
uv run python -m backend.database.import_excel
uv run python -m backend.rag.ingestion
uv run python test_graph.py
uv run uvicorn backend.main:app --reload
```

## Endpoints

- `GET /` — API metadata
- `GET /health` — DB connectivity, LLM key status, RAG chunk count
- `GET /api/stats` — Public record counts
- `GET /api/domains` — Public list of domains
- `POST /chat` — Ask a question (`{"question": "..."}`)
