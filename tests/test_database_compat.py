from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from sqlalchemy import create_engine, inspect, text

from app.config import sqlalchemy_database_url
from app.database import database
from app.database.models import Finding


class DatabaseCompatibilityTests(unittest.TestCase):
    def test_finding_id_model_accepts_generated_40_character_and_existing_32_character_ids(self):
        finding_id_column = Finding.__table__.c.finding_id
        self.assertEqual(finding_id_column.type.length, 40)
        self.assertEqual(Finding(finding_id="x" * 32).finding_id, "x" * 32)
        self.assertEqual(Finding(finding_id="x" * 40).finding_id, "x" * 40)

    def test_sqlite_url_is_preserved_and_postgresql_urls_select_psycopg(self):
        self.assertEqual(
            sqlalchemy_database_url("sqlite:///./data/arkspace.db"),
            "sqlite:///./data/arkspace.db",
        )
        self.assertEqual(
            sqlalchemy_database_url("postgresql://user:password@db.example/arkspace"),
            "postgresql+psycopg://user:password@db.example/arkspace",
        )
        self.assertEqual(
            sqlalchemy_database_url("postgres://user:password@db.example/arkspace"),
            "postgresql+psycopg://user:password@db.example/arkspace",
        )

    def test_postgresql_transactions_set_utc_without_connecting(self):
        # Engine construction and event dispatch do not open a network connection.
        postgres_engine = create_engine("postgresql+psycopg://localhost/arkspace")
        try:
            self.assertTrue(database._configure_postgresql_timezone(postgres_engine))
            connection = Mock()
            postgres_engine.dispatch.begin(connection)
            postgres_engine.dispatch.begin(connection)
            self.assertEqual(connection.exec_driver_sql.call_count, 2)
            connection.exec_driver_sql.assert_called_with("SET LOCAL TIME ZONE 'UTC'")
        finally:
            postgres_engine.dispose()

    def test_sqlite_engine_does_not_receive_postgresql_timezone_setting(self):
        with TemporaryDirectory() as directory:
            sqlite_engine = create_engine(f"sqlite:///{Path(directory) / 'utc_test.db'}")
            try:
                self.assertFalse(database._configure_postgresql_timezone(sqlite_engine))
                with sqlite_engine.connect() as connection:
                    self.assertEqual(connection.execute(text("SELECT 1")).scalar_one(), 1)
            finally:
                sqlite_engine.dispose()

    def test_sqlite_legacy_document_schema_migrates_without_losing_rows(self):
        with TemporaryDirectory() as directory:
            engine = create_engine(f"sqlite:///{Path(directory) / 'test.db'}")
            with engine.begin() as connection:
                connection.execute(text("""
                    CREATE TABLE documents (
                        id VARCHAR(36) PRIMARY KEY,
                        filename VARCHAR(255) NOT NULL,
                        stored_filename VARCHAR(255) NOT NULL,
                        processing_status VARCHAR(30) NOT NULL,
                        extracted_text_length INTEGER NOT NULL,
                        uploaded_at DATETIME NOT NULL
                    )
                """))
                connection.execute(text("""
                    INSERT INTO documents
                    (id, filename, stored_filename, processing_status, extracted_text_length, uploaded_at)
                    VALUES ('doc-1', 'policy.pdf', 'stored.pdf', 'indexed', 123, '2025-01-02 03:04:05')
                """))

            with patch.object(database, "engine", engine):
                database.create_tables()
                database.create_tables()

            columns = {column["name"] for column in inspect(engine).get_columns("documents")}
            self.assertTrue({"content_hash", "category", "description", "last_updated_at"}.issubset(columns))
            with engine.connect() as connection:
                row = connection.execute(text("""
                    SELECT filename, category, description, uploaded_at, last_updated_at
                    FROM documents WHERE id = 'doc-1'
                """)).one()
            self.assertEqual(row.filename, "policy.pdf")
            self.assertEqual(row.category, "Other")
            self.assertEqual(row.description, "")
            self.assertEqual(row.last_updated_at, row.uploaded_at)
            engine.dispose()

    def test_postgresql_migration_emits_only_additive_and_backfill_statements(self):
        class FakeEngine:
            dialect = SimpleNamespace(name="postgresql")

            def __init__(self):
                self.connection = Mock()
                self.transaction = Mock()
                self.transaction.__enter__ = Mock(return_value=self.connection)
                self.transaction.__exit__ = Mock(return_value=False)

            def begin(self):
                return self.transaction

        engine = FakeEngine()
        legacy_columns = {
            "id", "filename", "stored_filename", "processing_status",
            "extracted_text_length", "uploaded_at",
        }
        with patch.object(database, "inspect", return_value=Mock(
            get_columns=Mock(return_value=[{"name": name} for name in legacy_columns])
        )):
            database.migrate_document_schema(engine)

        statements = [str(call.args[0]) for call in engine.connection.execute.call_args_list]
        self.assertTrue(any("ADD COLUMN content_hash" in statement for statement in statements))
        self.assertTrue(any("ADD COLUMN category" in statement for statement in statements))
        self.assertTrue(any("ADD COLUMN description" in statement for statement in statements))
        self.assertTrue(any("ADD COLUMN last_updated_at TIMESTAMP WITH TIME ZONE" in statement for statement in statements))
        self.assertTrue(any("UPDATE documents SET last_updated_at = uploaded_at" in statement for statement in statements))
        self.assertTrue(any("ALTER COLUMN last_updated_at SET NOT NULL" in statement for statement in statements))
        self.assertFalse(any("DROP " in statement or "DELETE " in statement for statement in statements))


if __name__ == "__main__":
    unittest.main()
