import logging

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from backend.config import settings
from backend.database.connection import DB_INIT_ERROR, SessionLocal
from backend.database.queries import get_all_domains, get_domain_member_counts, get_public_stats
from backend.graph.workflow import chatbot
from backend.rag.retrieval import count_indexed_chunks

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

app = FastAPI(
    title="CCC Chatbot API",
    description="Backend API for the Cloud Computing Cell (CCC) society chatbot (Ira).",
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class ChatMessage(BaseModel):
    role: str = Field(..., pattern="^(user|assistant|bot)$")
    text: str = Field(..., min_length=1, max_length=4000)


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=1000)
    history: list[ChatMessage] = Field(default_factory=list)


class ChatResponse(BaseModel):
    question: str
    intent: str
    answer: str
    sources: list[str]
    llm_used: bool


@app.get("/")
def root():
    return {
        "name": "CCC Chatbot API",
        "assistant": "Ira",
        "version": "0.1.0",
        "docs": "/docs",
        "health": "/health",
    }


@app.get("/health")
def health_check():
    db_connected = False
    db_error = DB_INIT_ERROR
    try:
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
            db_connected = True
            db_error = None
    except (SQLAlchemyError, RuntimeError) as exc:
        logger.exception("Health check database failure")
        db_connected = False
        if not db_error:
            raw_msg = str(getattr(exc, "orig", exc)).splitlines()[0]
            # Strip potential URL/credential substrings before exposing a diagnostic label
            lower = raw_msg.lower()
            if "password authentication failed" in lower:
                db_error = "password_auth_failed"
            elif "network is unreachable" in lower or "cannot assign requested address" in lower:
                db_error = "ipv6_unreachable_use_session_pooler"
            elif "name or service not known" in lower or "failed to resolve" in lower:
                db_error = "dns_host_not_found"
            elif "tenant or user not found" in lower:
                db_error = "invalid_pooler_username"
            elif "timeout" in lower:
                db_error = "connection_timeout"
            else:
                db_error = type(exc).__name__

    return {
        "status": "ok" if db_connected else "degraded",
        "db_connected": db_connected,
        "db_error": db_error,
        "llm_configured": settings.llm_configured,
        "llm_providers": list(settings.configured_llm_providers),
        "rag_chunks": count_indexed_chunks(),
    }


@app.get("/api/stats")
def api_stats():
    try:
        with SessionLocal() as db:
            stats = get_public_stats(db)
            stats["rag_chunks"] = count_indexed_chunks()
            return stats
    except (SQLAlchemyError, RuntimeError):
        logger.exception("Database error in /api/stats")
        raise HTTPException(
            status_code=503, detail="Database is temporarily unavailable."
        )


@app.get("/api/domains")
def api_domains():
    try:
        with SessionLocal() as db:
            domains = get_all_domains(db)
            counts_by_code = {
                row["domain_code"]: int(row["member_count"])
                for row in get_domain_member_counts(db)
            }
            return [
                {
                    "domain_code": d.domain_code,
                    "name": d.name,
                    "description": d.description,
                    "key_technologies": d.key_technologies,
                    "prerequisites": d.prerequisites,
                    "learning_roadmap": d.learning_roadmap,
                    "useful_resources": d.useful_resources,
                    "consented_members": counts_by_code.get(d.domain_code, 0),
                }
                for d in domains
            ]
    except (SQLAlchemyError, RuntimeError):
        logger.exception("Database error in /api/domains")
        raise HTTPException(
            status_code=503, detail="Database is temporarily unavailable."
        )


@app.post("/chat", response_model=ChatResponse)
def chat(request: ChatRequest):
    question = request.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="Question cannot be empty.")

    recent_history = [
        {"role": "assistant" if m.role == "bot" else m.role, "text": m.text.strip()}
        for m in request.history[-12:]
        if m.text.strip()
    ]

    try:
        result = chatbot.invoke(
            {
                "question": question,
                "history": recent_history,
                "intent": "",
                "query_type": "",
                "search_term": "",
                "requested_links": [],
                "requested_member": "",
                "include_details": False,
                "context": "",
                "sources": [],
                "has_data": False,
                "db_error": False,
                "answer": "",
                "llm_used": False,
            }
        )
    except Exception:
        logger.exception("Unhandled error in /chat")
        raise HTTPException(
            status_code=500, detail="Something went wrong while processing your request."
        )

    return ChatResponse(
        question=question,
        intent=result.get("intent", "GENERAL_QUERY"),
        answer=result.get("answer", ""),
        sources=result.get("sources", []),
        llm_used=bool(result.get("llm_used", False)),
    )
