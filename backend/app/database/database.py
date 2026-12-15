from __future__ import annotations

from sqlalchemy import create_engine, inspect, text, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import DATABASE_URL


class Base(DeclarativeBase):
    pass


connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=connect_args)
if DATABASE_URL.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def enable_sqlite_foreign_keys(connection, _record) -> None:
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def create_tables() -> None:
    # Ensure new module models are registered before create_all on existing databases.
    from app.database import models  # noqa: F401
    Base.metadata.create_all(bind=engine)
    document_columns = {column["name"] for column in inspect(engine).get_columns("documents")}
    if "content_hash" not in document_columns:
        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE documents ADD COLUMN content_hash VARCHAR(64)"))
    # Add document metadata to existing SQLite databases without dropping user data.
    if engine.dialect.name == "sqlite":
        columns = {column["name"] for column in inspect(engine).get_columns("documents")}
        with engine.begin() as connection:
            if "category" not in columns:
                connection.execute(text("ALTER TABLE documents ADD COLUMN category VARCHAR(50) NOT NULL DEFAULT 'Other'"))
            if "description" not in columns:
                connection.execute(text("ALTER TABLE documents ADD COLUMN description VARCHAR(2000) NOT NULL DEFAULT ''"))
            if "last_updated_at" not in columns:
                connection.execute(text("ALTER TABLE documents ADD COLUMN last_updated_at DATETIME"))
                connection.execute(text("UPDATE documents SET last_updated_at = uploaded_at WHERE last_updated_at IS NULL"))
