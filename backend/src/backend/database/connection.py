import logging

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from backend.config import settings

logger = logging.getLogger(__name__)


def _normalize_database_url(url: str | None) -> str | None:
    if not url:
        return None
    cleaned = url.strip().strip('"').strip("'")
    if not cleaned:
        return None
    if cleaned.startswith("postgres://"):
        cleaned = "postgresql+psycopg://" + cleaned[len("postgres://") :]
    elif cleaned.startswith("postgresql://"):
        cleaned = "postgresql+psycopg://" + cleaned[len("postgresql://") :]
    # Ensure TLS for Supabase hosts when sslmode is not already specified
    if ("supabase.co" in cleaned or "supabase.com" in cleaned) and "sslmode=" not in cleaned:
        sep = "&" if "?" in cleaned else "?"
        cleaned = f"{cleaned}{sep}sslmode=require"
    return cleaned


DATABASE_URL = _normalize_database_url(settings.database_url)

engine = None
_SessionFactory = None
DB_INIT_ERROR: str | None = None

if DATABASE_URL:
    try:
        engine = create_engine(
            DATABASE_URL,
            pool_pre_ping=True,
        )
        _SessionFactory = sessionmaker(
            bind=engine,
            autoflush=False,
            autocommit=False,
        )
    except Exception as exc:
        DB_INIT_ERROR = f"Invalid DATABASE_URL format ({type(exc).__name__})."
        logger.error("Failed to initialize SQLAlchemy engine: %s", DB_INIT_ERROR)
else:
    DB_INIT_ERROR = "DATABASE_URL is not configured."


def SessionLocal():
    if _SessionFactory is None:
        raise RuntimeError(
            DB_INIT_ERROR
            or "DATABASE_URL is not configured. Set it in backend/.env or deployment environment variables."
        )
    return _SessionFactory()


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
