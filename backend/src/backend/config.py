from dataclasses import dataclass
from pathlib import Path
import os

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BACKEND_DIR.parent
ENV_FILE = BACKEND_DIR / ".env"

# Load backend/.env regardless of current working directory
load_dotenv(ENV_FILE)


def _parse_origins(raw: str) -> list[str]:
    return [origin.strip() for origin in raw.split(",") if origin.strip()]


def _clean_secret(value: str | None) -> str | None:
    if not value:
        return None
    cleaned = value.strip().strip('"').strip("'")
    return cleaned or None


@dataclass(frozen=True)
class Settings:
    database_url: str | None = _clean_secret(os.getenv("DATABASE_URL"))
    google_api_key: str | None = _clean_secret(
        os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
    )
    gemini_model: str = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    gemini_embedding_model: str = os.getenv(
        "GEMINI_EMBEDDING_MODEL", "models/gemini-embedding-001"
    )
    cors_origins: tuple[str, ...] = tuple(
        _parse_origins(
            os.getenv(
                "CORS_ORIGINS",
                "http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000,https://ccc-chatbot.netlify.app",
            )
        )
    )
    data_dir: Path = PROJECT_ROOT / "data"
    excel_path: Path = PROJECT_ROOT / "data" / "CCC_Chatbot_Data.xlsx"
    society_docs_dir: Path = PROJECT_ROOT / "data" / "society_docs"
    rag_index_path: Path = PROJECT_ROOT / "data" / "rag_index.json"

    @property
    def llm_configured(self) -> bool:
        return bool(self.google_api_key and self.google_api_key.strip())


settings = Settings()
