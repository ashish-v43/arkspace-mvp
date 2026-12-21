from __future__ import annotations

import hashlib
import sqlite3
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from sqlalchemy import create_engine

from app.database.database import Base
from app.database.models import Document
from app import migrate_sqlite_to_postgres as migration


def expected_counts(documents=1):
    return {
        "documents": documents,
        "document_summaries": 0,
        "compliance_controls": 0,
        "control_assessments": 0,
        "control_evidence": 0,
        "findings": 0,
        "finding_evidence": 0,
        "finding_progress": 0,
    }


def make_source(root: Path) -> tuple[Path, dict[str, int]]:
    root.mkdir(parents=True, exist_ok=True)
    backup = root / "arkspace.db"
    source_engine = create_engine(f"sqlite:///{backup}")
    Base.metadata.create_all(source_engine)
    pdf_dir = root / "evidence"
    pdf_dir.mkdir()
    pdf_bytes = b"%PDF-1.4 synthetic backup test"
    (pdf_dir / "doc-1.pdf").write_bytes(pdf_bytes)
    with source_engine.begin() as connection:
        connection.execute(Base.metadata.tables["documents"].insert(), {
            "id": "doc-1",
            "filename": "policy.pdf",
            "stored_filename": "doc-1.pdf",
            "processing_status": "indexed",
            "extracted_text_length": 123,
            "category": "Policy",
            "description": "Synthetic test fixture",
            "uploaded_at": datetime(2025, 1, 2, 3, 4, 5),
            "last_updated_at": datetime(2025, 1, 2, 3, 4, 5),
            "content_hash": hashlib.sha256(pdf_bytes).hexdigest(),
        })
    source_engine.dispose()
    return backup, expected_counts()


class Transaction:
    def __init__(self, connection):
        self.connection = connection
        self.committed = False
        self.rolled_back = False

    def __enter__(self):
        return self.connection

    def __exit__(self, exc_type, _exc, _traceback):
        self.rolled_back = exc_type is not None
        self.committed = exc_type is None
        return False


class FakePostgresConnection:
    def __init__(self, *, fail_on_insert=False, insert_error=None):
        self.inserted_tables = []
        self.fail_on_insert = fail_on_insert
        self.insert_error = insert_error

    def execute(self, statement, params=None):
        if getattr(statement, "is_insert", False):
            table_name = statement.table.name
            self.inserted_tables.append(table_name)
            if self.insert_error is not None:
                raise self.insert_error
            if self.fail_on_insert:
                raise RuntimeError("synthetic database insertion failure")
        return Mock()


class FakePostgresEngine:
    def __init__(self, connection):
        self.dialect = SimpleNamespace(name="postgresql", driver="psycopg")
        self.url = SimpleNamespace(host="pooler.example", username="postgres.project-ref")
        self.connection = connection
        self.transaction = Transaction(connection)

    def begin(self):
        return self.transaction

    def connect(self):
        connection = self.connection

        class ReadConnection:
            def __enter__(self):
                return connection

            def __exit__(self, exc_type, _exc, _traceback):
                return False

        return ReadConnection()


class SourceMigrationTests(unittest.TestCase):
    def test_finding_id_migration_is_guarded_additive_and_does_not_truncate(self):
        migration_sql = (
            Path(__file__).resolve().parents[1]
            / "backend"
            / "migrations"
            / "002_widen_finding_id.sql"
        ).read_text()
        normalized = " ".join(migration_sql.lower().split())
        self.assertIn("public.findings", normalized)
        self.assertIn("column_name = 'finding_id'", normalized)
        self.assertIn("current_type <> 'character varying'", normalized)
        self.assertIn("current_length < 40", normalized)
        self.assertIn("alter column finding_id type varchar(40)", normalized)
        for forbidden in ("drop table", "drop column", "delete from", "truncate ", "left(", "substring("):
            self.assertNotIn(forbidden, normalized)

    def test_import_order_is_dependency_safe_and_excludes_vectors(self):
        self.assertEqual(migration.IMPORT_ORDER, (
            "compliance_controls", "documents", "control_assessments", "document_summaries",
            "control_evidence", "findings", "finding_evidence", "finding_progress",
        ))
        self.assertNotIn("arkspace_document_chunks", migration.IMPORT_ORDER)

    def test_cli_requires_explicit_execution_flag(self):
        required = [
            "--expected-host", "pooler.example",
            "--expected-url-user", "postgres.project-ref",
            "--expected-database", "postgres",
        ]
        dry_run = migration._arguments(required)
        self.assertFalse(dry_run.execute)
        self.assertFalse(dry_run.confirm_event_timestamps_utc)
        execute = migration._arguments([*required, "--execute", "--confirm-event-timestamps-utc"])
        self.assertTrue(execute.execute)
        self.assertTrue(execute.confirm_event_timestamps_utc)
        self.assertFalse(hasattr(execute, "assume_naive_utc"))

    def test_backup_is_opened_read_only_and_pdf_metadata_hashes_are_checked(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            backup, counts = make_source(root)
            snapshot = migration.read_source_snapshot(
                backup,
                pdf_root=root / "evidence",
                expected_counts=counts,
            )
            self.assertEqual(snapshot.counts, counts)
            self.assertEqual(snapshot.pdf_count, 1)
            self.assertEqual(snapshot.pdf_hashes_checked, 1)
            self.assertEqual(snapshot.foreign_key_violations, 0)
            self.assertEqual(snapshot.naive_event_timestamp_count, 2)
            self.assertEqual(snapshot.calendar_due_date_count, 0)
            with self.assertRaises(sqlite3.OperationalError):
                connection = sqlite3.connect(migration._quote_sqlite_path(backup), uri=True)
                try:
                    connection.execute("CREATE TABLE forbidden_write (id INTEGER)")
                finally:
                    connection.close()

    def test_pdf_hash_mismatch_refuses_snapshot(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            backup, counts = make_source(root)
            (root / "evidence" / "doc-1.pdf").write_bytes(b"%PDF-1.4 changed fixture")
            with self.assertRaisesRegex(migration.RelationalMigrationError, "content hash"):
                migration.read_source_snapshot(backup, pdf_root=root / "evidence", expected_counts=counts)


class TimestampConversionTests(unittest.TestCase):
    def test_naive_event_timestamp_is_converted_to_utc(self):
        converted, was_naive = migration._convert_event_timestamp("2025-01-02 03:04:05")
        self.assertTrue(was_naive)
        self.assertEqual(converted, datetime(2025, 1, 2, 3, 4, 5, tzinfo=timezone.utc))

    def test_aware_event_timestamp_is_normalized_without_changing_the_instant(self):
        converted, was_naive = migration._convert_event_timestamp("2025-01-02T05:04:05+02:00")
        self.assertFalse(was_naive)
        self.assertEqual(converted, datetime(2025, 1, 2, 3, 4, 5, tzinfo=timezone.utc))

    def test_due_date_preserves_calendar_day_at_utc_midnight(self):
        converted = migration._convert_calendar_due_date("2025-01-02 00:00:00")
        self.assertEqual(converted.date().isoformat(), "2025-01-02")
        self.assertEqual(converted, datetime(2025, 1, 2, 0, 0, tzinfo=timezone.utc))

    def test_null_timestamps_remain_null(self):
        self.assertEqual(migration._convert_event_timestamp(None), (None, False))
        self.assertIsNone(migration._convert_calendar_due_date(None))

    def test_invalid_event_or_non_calendar_due_date_is_rejected(self):
        with self.assertRaisesRegex(migration.RelationalMigrationError, "could not be parsed"):
            migration._convert_event_timestamp("not-a-timestamp")
        with self.assertRaisesRegex(migration.RelationalMigrationError, "calendar date"):
            migration._convert_calendar_due_date("2025-01-02 01:00:00")
        with self.assertRaisesRegex(migration.RelationalMigrationError, "calendar date"):
            migration._convert_calendar_due_date("2025-01-02T00:00:00+02:00")


class PostgresImportTests(unittest.TestCase):
    def _snapshot(self):
        counts = expected_counts()
        rows = {table_name: [] for table_name in migration.IMPORT_ORDER}
        rows["documents"] = [{
            "id": "doc-1", "filename": "policy.pdf", "stored_filename": "doc-1.pdf",
            "processing_status": "indexed", "extracted_text_length": 123, "category": "Policy",
            "description": "synthetic", "uploaded_at": datetime(2025, 1, 2, tzinfo=migration.timezone.utc),
            "last_updated_at": datetime(2025, 1, 2, tzinfo=migration.timezone.utc), "content_hash": None,
        }]
        return migration.SourceSnapshot(rows, counts, 1, 0, 0, 0, "ok", 0)

    def test_preflight_checks_empty_destination_without_inserting(self):
        connection = FakePostgresConnection()
        engine = FakePostgresEngine(connection)
        empty_counts = {table: 0 for table in migration.IMPORT_ORDER}
        with patch.object(migration, "_check_postgres_schema"), \
             patch.object(migration, "_destination_counts", return_value=empty_counts), \
             patch.object(migration, "_assert_no_foreign_key_orphans"):
            result = migration.preflight(
                engine,
                self._snapshot(),
                expected_host="pooler.example",
                expected_url_user="postgres.project-ref",
                expected_database="postgres",
            )
        self.assertEqual(result, empty_counts)
        self.assertEqual(connection.inserted_tables, [])

    def test_import_uses_dependency_order_and_commits_all_records(self):
        connection = FakePostgresConnection()
        engine = FakePostgresEngine(connection)
        counts = expected_counts()
        destination_counts = {table: 0 for table in migration.IMPORT_ORDER}
        with patch.object(migration, "_check_postgres_schema"), \
             patch.object(migration, "_lock_destination_tables"), \
             patch.object(migration, "_destination_counts", side_effect=[destination_counts, counts]), \
             patch.object(migration, "_assert_no_foreign_key_orphans"), \
             patch.object(migration, "_verify_document_metadata"), \
             patch.object(migration, "_reset_sequences"):
            result = migration.import_snapshot(
                engine,
                self._snapshot(),
                confirm_event_timestamps_utc=True,
                expected_host="pooler.example",
                expected_url_user="postgres.project-ref",
                expected_database="postgres",
            )
        self.assertEqual(connection.inserted_tables, ["documents"])
        self.assertEqual(result, counts)
        self.assertTrue(engine.transaction.committed)
        self.assertFalse(engine.transaction.rolled_back)

    def test_existing_destination_records_refuse_import_and_roll_back(self):
        connection = FakePostgresConnection()
        engine = FakePostgresEngine(connection)
        nonempty = {table: 1 if table == "documents" else 0 for table in migration.IMPORT_ORDER}
        with patch.object(migration, "_check_postgres_schema"), \
             patch.object(migration, "_lock_destination_tables"), \
             patch.object(migration, "_destination_counts", return_value=nonempty):
            with self.assertRaisesRegex(migration.RelationalMigrationError, "Refusing to merge"):
                migration.import_snapshot(
                    engine,
                    self._snapshot(),
                    confirm_event_timestamps_utc=True,
                    expected_host="pooler.example",
                    expected_url_user="postgres.project-ref",
                    expected_database="postgres",
                )
        self.assertEqual(connection.inserted_tables, [])
        self.assertTrue(engine.transaction.rolled_back)

    def test_insert_failure_rolls_back_transaction(self):
        connection = FakePostgresConnection(fail_on_insert=True)
        engine = FakePostgresEngine(connection)
        destination_counts = {table: 0 for table in migration.IMPORT_ORDER}
        with patch.object(migration, "_check_postgres_schema"), \
             patch.object(migration, "_lock_destination_tables"), \
             patch.object(migration, "_destination_counts", return_value=destination_counts), \
             patch.object(migration, "_assert_no_foreign_key_orphans"), \
             patch.object(migration, "_verify_document_metadata"), \
             patch.object(migration, "_reset_sequences"):
            with self.assertRaisesRegex(migration.RelationalMigrationError, "transaction was rolled back"):
                migration.import_snapshot(
                    engine,
                    self._snapshot(),
                    confirm_event_timestamps_utc=True,
                    expected_host="pooler.example",
                    expected_url_user="postgres.project-ref",
                    expected_database="postgres",
                )
        self.assertTrue(engine.transaction.rolled_back)

    def test_postgres_failure_reports_only_sanitized_diagnostics_and_rolls_back(self):
        class SyntheticPostgresError(Exception):
            sqlstate = "23505"
            diag = SimpleNamespace(
                constraint_name="uq_documents_filename",
                column_name="filename",
                table_name="documents",
                message_primary="duplicate value contains PRIVATE_DOCUMENT_TEXT",
            )

            def __str__(self):
                return "connection=postgresql://user:SECRET@host/db PRIVATE_DOCUMENT_TEXT"

        connection = FakePostgresConnection(insert_error=SyntheticPostgresError())
        engine = FakePostgresEngine(connection)
        destination_counts = {table: 0 for table in migration.IMPORT_ORDER}
        with patch.object(migration, "_check_postgres_schema"), \
             patch.object(migration, "_lock_destination_tables"), \
             patch.object(migration, "_destination_counts", return_value=destination_counts):
            with self.assertRaises(migration.RelationalMigrationError) as raised:
                migration.import_snapshot(
                    engine,
                    self._snapshot(),
                    confirm_event_timestamps_utc=True,
                    expected_host="pooler.example",
                    expected_url_user="postgres.project-ref",
                    expected_database="postgres",
                )

        diagnostic = str(raised.exception)
        self.assertIn("stage inserting source rows", diagnostic)
        self.assertIn("table documents", diagnostic)
        self.assertIn("SQLSTATE 23505", diagnostic)
        self.assertIn("constraint uq_documents_filename", diagnostic)
        self.assertIn("column filename", diagnostic)
        self.assertIn("constraint violation", diagnostic)
        self.assertIn("transaction was rolled back", diagnostic)
        self.assertNotIn("SECRET", diagnostic)
        self.assertNotIn("PRIVATE_DOCUMENT_TEXT", diagnostic)
        self.assertNotIn("postgresql://", diagnostic)
        self.assertTrue(engine.transaction.rolled_back)

    def test_naive_event_timestamps_require_specific_utc_confirmation(self):
        engine = FakePostgresEngine(FakePostgresConnection())
        snapshot = self._snapshot()
        snapshot = migration.SourceSnapshot(
            snapshot.rows, snapshot.counts, snapshot.pdf_count, snapshot.pdf_hashes_checked,
            1, snapshot.calendar_due_date_count, snapshot.integrity_result, snapshot.foreign_key_violations,
        )
        with self.assertRaisesRegex(migration.RelationalMigrationError, "--confirm-event-timestamps-utc"):
            migration.import_snapshot(
                engine,
                snapshot,
                confirm_event_timestamps_utc=False,
                expected_host="pooler.example",
                expected_url_user="postgres.project-ref",
                expected_database="postgres",
            )
        self.assertFalse(engine.transaction.committed)


if __name__ == "__main__":
    unittest.main()
