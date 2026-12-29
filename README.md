# CCC Chatbot

Backend API and LangGraph workflow for the **Cloud Computing Cell (CCC)** society chatbot.

## Structure

```text
CCC_Chatbot/
├── backend/
│   ├── pyproject.toml
│   ├── .env.example
│   ├── test_graph.py
│   └── src/backend/
│       ├── config.py          # Environment & paths
│       ├── main.py            # FastAPI server
│       ├── database/          # SQLAlchemy models, queries, Excel importer
│       ├── graph/             # LangGraph state, nodes, routing, workflow
│       ├── rag/               # Document ingestion, embeddings, retrieval
│       └── services/          # LLM intent classification & grounded responses
├── data/
│   ├── CCC_Chatbot_Data.xlsx  # Society workbook (7 sheets)
│   └── society_docs/          # Drop .md / .txt / .json / .pdf docs here for RAG
└── frontend/                  # React + Vite UI (Ira floating widget)
```

## Quick Start

### Backend
```bash
cd backend
uv sync
cp .env.example .env           # set DATABASE_URL and GOOGLE_API_KEY
uv run python -m backend.database.init_db
uv run python -m backend.database.import_excel
uv run python -m backend.rag.ingestion
uv run python test_graph.py
uv run uvicorn backend.main:app --reload
```

### Frontend (Ira UI)
```bash
cd frontend
npm install
npm run dev
```
Open `http://localhost:5173` (ensure the backend is running on `http://127.0.0.1:8000`).

API docs: `http://127.0.0.1:8000/docs`

## Privacy Rules

- Only members with `Sharing Consent = Yes` are returned by member queries and chatbot answers.
- Only `SocietyInfo` entries with `Visibility = Public` are exposed.
- Never commit `backend/.env` or personal contact details.
