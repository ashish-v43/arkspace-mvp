from __future__ import annotations

from sqlalchemy import create_engine, inspect, text, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import DATABASE_URL


class Base(DeclarativeBase):
    pass


connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=connect_args)


def _set_postgresql_transaction_timezone(connection) -> None:
    """Keep timestamp reads and date-facing API behavior consistent in every transaction."""
    connection.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")


def _configure_postgresql_timezone(target_engine) -> bool:
    """Set UTC at each SQLAlchemy transaction start, including pooled checkouts."""
    if target_engine.dialect.name != "postgresql":
        return False
    event.listen(target_engine, "begin", _set_postgresql_transaction_timezone)
    return True


_configure_postgresql_timezone(engine)

if DATABASE_URL.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def enable_sqlite_foreign_keys(connection, _record) -> None:
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def create_tables() -> None:
    # Ensure all current models are registered before creating any missing tables.
    from app.database import models  # noqa: F401
    Base.metadata.create_all(bind=engine)
    migrate_document_schema(engine)


def migrate_document_schema(target_engine) -> None:
    """Idempotently add document columns introduced after the original schema.

    This migration only adds nullable/defaulted metadata and backfills timestamps;
    it does not drop, rename, or rewrite existing document data.
    """
    columns = {column["name"] for column in inspect(target_engine).get_columns("documents")}
    dialect = target_engine.dialect.name
    if dialect not in {"sqlite", "postgresql"}:
        raise RuntimeError(f"Document schema migration is unsupported for database dialect: {dialect}.")

    with target_engine.begin() as connection:
        if "content_hash" not in columns:
            connection.execute(text("ALTER TABLE documents ADD COLUMN content_hash VARCHAR(64)"))
        if "category" not in columns:
            connection.execute(text("ALTER TABLE documents ADD COLUMN category VARCHAR(50) NOT NULL DEFAULT 'Other'"))
        if "description" not in columns:
            connection.execute(text("ALTER TABLE documents ADD COLUMN description VARCHAR(2000) NOT NULL DEFAULT ''"))
        if "last_updated_at" not in columns:
            timestamp_type = "TIMESTAMP WITH TIME ZONE" if dialect == "postgresql" else "DATETIME"
            connection.execute(text(f"ALTER TABLE documents ADD COLUMN last_updated_at {timestamp_type}"))
        connection.execute(text(
            "UPDATE documents SET last_updated_at = uploaded_at WHERE last_updated_at IS NULL"
        ))
        if dialect == "postgresql":
            connection.execute(text(
                "ALTER TABLE documents ALTER COLUMN last_updated_at SET DEFAULT CURRENT_TIMESTAMP"
            ))
            connection.execute(text(
                "ALTER TABLE documents ALTER COLUMN last_updated_at SET NOT NULL"
            ))
