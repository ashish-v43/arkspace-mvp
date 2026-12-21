from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _cors_origins() -> list[str]:
    value = os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
    return [origin.strip() for origin in value.split(",") if origin.strip()]


def sqlalchemy_database_url(value: str) -> str:
    """Select the installed PostgreSQL driver for standard Supabase URLs."""
    if value.startswith("postgres://"):
        return "postgresql+psycopg://" + value.removeprefix("postgres://")
    if value.startswith("postgresql://"):
        return "postgresql+psycopg://" + value.removeprefix("postgresql://")
    return value


def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    normalized = value.strip().lower()
    if normalized not in {"true", "false", "1", "0", "yes", "no"}:
        raise RuntimeError(f"{name} must be set to true or false.")
    return normalized in {"true", "1", "yes"}


DATABASE_URL = sqlalchemy_database_url(
    os.getenv("DATABASE_URL", f"sqlite:///{BASE_DIR / 'data' / 'arkspace.db'}")
)
IS_SQLITE = DATABASE_URL.startswith("sqlite")
# PostgreSQL deployments are closed to writes unless an operator deliberately
# enables writable mode. SQLite local development remains writable by default.
READ_ONLY_MODE = _env_bool("READ_ONLY_MODE", not IS_SQLITE)
# Preserve the existing local development workflow, but require explicit
# opt-in before a PostgreSQL application process changes the target schema.
AUTO_INIT_DATABASE = _env_bool("AUTO_INIT_DATABASE", IS_SQLITE)
AUTO_SEED_CONTROLS = _env_bool("AUTO_SEED_CONTROLS", IS_SQLITE)
UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", str(BASE_DIR / "uploads")))
MAX_UPLOAD_SIZE_BYTES = int(os.getenv("MAX_UPLOAD_SIZE_BYTES", str(10 * 1024 * 1024)))
CORS_ORIGINS = _cors_origins()
QDRANT_PATH = Path(os.getenv("QDRANT_PATH", str(BASE_DIR / "data" / "qdrant")))
QDRANT_MODE = os.getenv("QDRANT_MODE", "embedded").strip().lower()
QDRANT_URL = os.getenv("QDRANT_URL", "").strip()
QDRANT_API_KEY = os.getenv("QDRANT_API_KEY") or None
VECTOR_STORE = os.getenv("VECTOR_STORE", "qdrant").strip().lower()
STORAGE_MODE = os.getenv("STORAGE_MODE", "local").strip().lower()
SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
SUPABASE_SECRET_KEY = os.getenv("SUPABASE_SECRET_KEY") or None
SUPABASE_STORAGE_BUCKET = os.getenv("SUPABASE_STORAGE_BUCKET", "arkspace-documents").strip()
QDRANT_COLLECTION = os.getenv("QDRANT_COLLECTION", "arkspace_document_chunks")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
FASTEMBED_CACHE_PATH = Path(os.getenv("FASTEMBED_CACHE_PATH", str(BASE_DIR / "cache" / "fastembed")))
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
GROQ_MODEL = os.getenv("GROQ_MODEL", "llama-3.1-8b-instant")
RETRIEVAL_SCORE_THRESHOLD = float(os.getenv("RETRIEVAL_SCORE_THRESHOLD", "0.35"))


def validate_runtime_configuration() -> None:
    """Fail early on incompatible backend modes without exposing setting values."""
    if STORAGE_MODE not in {"local", "supabase"}:
        raise RuntimeError("STORAGE_MODE must be either 'local' or 'supabase'.")
    if VECTOR_STORE not in {"qdrant", "pgvector"}:
        raise RuntimeError("VECTOR_STORE must be either 'qdrant' or 'pgvector'.")
    if QDRANT_MODE not in {"embedded", "server"}:
        raise RuntimeError("QDRANT_MODE must be either 'embedded' or 'server'.")
    if VECTOR_STORE == "pgvector" and not DATABASE_URL.startswith("postgresql+psycopg://"):
        raise RuntimeError("VECTOR_STORE=pgvector requires a PostgreSQL DATABASE_URL using psycopg 3.")
    if VECTOR_STORE == "qdrant" and QDRANT_MODE == "server" and not QDRANT_URL:
        raise RuntimeError("QDRANT_URL must be set when QDRANT_MODE=server.")
    if STORAGE_MODE == "supabase" and not (SUPABASE_URL and SUPABASE_SECRET_KEY and SUPABASE_STORAGE_BUCKET):
        raise RuntimeError("Supabase storage requires SUPABASE_URL, SUPABASE_SECRET_KEY, and SUPABASE_STORAGE_BUCKET.")
    if READ_ONLY_MODE:
        if not DATABASE_URL.startswith("postgresql+psycopg://"):
            raise RuntimeError("READ_ONLY_MODE requires the PostgreSQL application database.")
        if STORAGE_MODE != "supabase" or VECTOR_STORE != "pgvector":
            raise RuntimeError("READ_ONLY_MODE requires Supabase Storage and pgvector cloud modes.")
        if not GROQ_API_KEY:
            raise RuntimeError("GROQ_API_KEY is required when READ_ONLY_MODE is enabled.")
        if AUTO_INIT_DATABASE or AUTO_SEED_CONTROLS:
            raise RuntimeError("READ_ONLY_MODE cannot be combined with database initialization or control seeding.")
