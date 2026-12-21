"""One-time, all-or-nothing relational import from the verified SQLite backup.

Default mode is read-only preflight. ``--execute`` is required to write any
records. This utility intentionally does not touch the pgvector table.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sqlite3
import sys
from dataclasses import dataclass
from datetime import datetime, time, timezone
from pathlib import Path
from typing import Iterable

from sqlalchemy import Engine, inspect, text
from sqlalchemy.engine import Connection

from app.config import BASE_DIR, DATABASE_URL
from app.database.database import Base, engine
from app.database import models as _models  # noqa: F401 - register all ORM tables
from app.schema_init import APPLICATION_TABLES, _verify_created_schema

DEFAULT_BACKUP = Path(r"C:\Users\ashva\Desktop\projects\arkspaceBackups\arkspace.db")
IMPORT_ORDER = (
    "compliance_controls",
    "documents",
    "control_assessments",
    "document_summaries",
    "control_evidence",
    "findings",
    "finding_evidence",
    "finding_progress",
)
EXPECTED_COUNTS = {
    "documents": 2,
    "document_summaries": 1,
    "compliance_controls": 10,
    "control_assessments": 1,
    "control_evidence": 1,
    "findings": 1,
    "finding_evidence": 1,
    "finding_progress": 0,
}
SEQUENCE_TABLES = ("document_summaries", "findings", "finding_progress")
FOREIGN_KEYS = (
    ("document_summaries", "document_id", "documents", "id"),
    ("control_assessments", "control_id", "compliance_controls", "id"),
    ("control_evidence", "control_id", "compliance_controls", "id"),
    ("control_evidence", "document_id", "documents", "id"),
    ("findings", "control_id", "compliance_controls", "id"),
    ("finding_evidence", "finding_pk", "findings", "id"),
    ("finding_evidence", "document_id", "documents", "id"),
    ("finding_progress", "finding_pk", "findings", "id"),
)
UTC_EVENT_FIELDS = {
    "documents": ("uploaded_at", "last_updated_at"),
    "document_summaries": ("generated_at",),
    "control_assessments": ("last_assessed_at",),
    "findings": ("created_at", "updated_at", "resolved_at"),
    "finding_progress": ("created_at",),
}
CALENDAR_DATE_FIELDS = {("findings", "due_date")}
DOCUMENT_VALIDATION_COLUMNS = (
    "id", "filename", "stored_filename", "processing_status", "extracted_text_length",
    "category", "description", "uploaded_at", "last_updated_at", "content_hash",
)


class RelationalMigrationError(RuntimeError):
    """A source, target, or safety validation failed."""


@dataclass(frozen=True)
class SourceSnapshot:
    rows: dict[str, list[dict]]
    counts: dict[str, int]
    pdf_count: int
    pdf_hashes_checked: int
    naive_event_timestamp_count: int
    calendar_due_date_count: int
    integrity_result: str
    foreign_key_violations: int


def _quote_sqlite_path(path: Path) -> str:
    return path.resolve().as_uri() + "?mode=ro"


def _open_source_readonly(source_path: Path) -> sqlite3.Connection:
    source = source_path.resolve()
    active_default = (BASE_DIR / "data" / "arkspace.db").resolve()
    if source == active_default:
        raise RelationalMigrationError("The source path resolves to the active local SQLite database; use the verified backup instead.")
    if not source.is_file():
        raise RelationalMigrationError("The specified read-only SQLite backup file does not exist.")
    try:
        connection = sqlite3.connect(_quote_sqlite_path(source), uri=True)
        connection.row_factory = sqlite3.Row
        return connection
    except sqlite3.Error as error:
        raise RelationalMigrationError("The verified SQLite backup could not be opened read-only.") from error


def _parse_source_datetime(value: object) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        rendered = str(value).strip()
        if rendered.endswith("Z"):
            rendered = rendered[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(rendered)
        except ValueError as error:
            raise RelationalMigrationError("A source timestamp could not be parsed; no data was imported.") from error
    return parsed


def _convert_event_timestamp(value: object) -> tuple[datetime | None, bool]:
    """Convert only known application event fields to UTC-aware timestamps."""
    parsed = _parse_source_datetime(value)
    if parsed is None:
        return None, False
    was_naive = parsed.tzinfo is None
    if was_naive:
        return parsed.replace(tzinfo=timezone.utc), True
    return parsed.astimezone(timezone.utc), False


def _convert_calendar_due_date(value: object) -> datetime | None:
    """Keep the SQLite calendar day and represent it as UTC midnight for the existing TIMESTAMPTZ column."""
    parsed = _parse_source_datetime(value)
    if parsed is None:
        return None
    if parsed.tzinfo is not None or parsed.time() != time.min:
        raise RelationalMigrationError("A source due_date is not a timezone-naive midnight calendar date.")
    return datetime.combine(parsed.date(), time.min, tzinfo=timezone.utc)


def _document_pdf_matches(
    documents: list[dict],
    pdf_root: Path,
) -> tuple[int, int]:
    root = pdf_root.resolve()
    if not root.is_dir():
        raise RelationalMigrationError("The configured backup PDF directory does not exist.")
    found = 0
    hashes_checked = 0
    for document in documents:
        stored_name = document.get("stored_filename")
        if not isinstance(stored_name, str) or not stored_name or Path(stored_name).name != stored_name:
            raise RelationalMigrationError("A source document has an invalid stored filename.")
        matches = []
        for candidate in root.rglob(stored_name):
            try:
                resolved = candidate.resolve(strict=True)
                resolved.relative_to(root)
            except (OSError, ValueError):
                continue
            if resolved.is_file():
                matches.append(resolved)
        unique_matches = set(matches)
        if len(unique_matches) != 1:
            raise RelationalMigrationError("Each source document must match exactly one backed-up PDF file.")
        pdf_path = next(iter(unique_matches))
        try:
            contents = pdf_path.read_bytes()
        except OSError as error:
            raise RelationalMigrationError("A backed-up PDF could not be read for validation.") from error
        if not contents.startswith(b"%PDF-"):
            raise RelationalMigrationError("A stored document filename does not identify a valid PDF file.")
        stored_hash = document.get("content_hash")
        if stored_hash:
            if not re.fullmatch(r"[0-9a-fA-F]{64}", str(stored_hash)):
                raise RelationalMigrationError("A source document content hash has an invalid format.")
            hashes_checked += 1
            if hashlib.sha256(contents).hexdigest().lower() != str(stored_hash).lower():
                raise RelationalMigrationError("A backed-up PDF does not match its source document content hash.")
        found += 1
    return found, hashes_checked


def read_source_snapshot(
    source_path: Path,
    *,
    pdf_root: Path | None = None,
    expected_counts: dict[str, int] | None = None,
) -> SourceSnapshot:
    expected = expected_counts or EXPECTED_COUNTS
    connection = _open_source_readonly(source_path)
    try:
        integrity_result = str(connection.execute("PRAGMA integrity_check").fetchone()[0])
        if integrity_result.lower() != "ok":
            raise RelationalMigrationError("SQLite integrity validation failed for the source backup.")
        fk_violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        if fk_violations:
            raise RelationalMigrationError("SQLite foreign-key validation failed for the source backup.")

        present_tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        }
        if present_tables != APPLICATION_TABLES:
            raise RelationalMigrationError("The source backup does not contain exactly the eight expected application tables.")

        rows: dict[str, list[dict]] = {}
        counts: dict[str, int] = {}
        naive_event_count = 0
        calendar_due_date_count = 0
        for table_name in IMPORT_ORDER:
            model_table = Base.metadata.tables[table_name]
            source_columns = {
                row["name"]
                for row in connection.execute(f'PRAGMA table_info("{table_name}")')
            }
            expected_columns = {column.name for column in model_table.columns}
            if source_columns != expected_columns:
                raise RelationalMigrationError(f"The source schema for {table_name} does not match current SQLAlchemy metadata.")
            table_rows = [dict(row) for row in connection.execute(f'SELECT * FROM "{table_name}"')]
            counts[table_name] = len(table_rows)
            if counts[table_name] != expected.get(table_name):
                raise RelationalMigrationError(f"The source row count for {table_name} does not match the verified backup manifest.")
            for row in table_rows:
                for column_name in UTC_EVENT_FIELDS.get(table_name, ()):
                    converted, was_naive = _convert_event_timestamp(row[column_name])
                    row[column_name] = converted
                    naive_event_count += int(was_naive)
                for calendar_table, column_name in CALENDAR_DATE_FIELDS:
                    if calendar_table == table_name:
                        row[column_name] = _convert_calendar_due_date(row[column_name])
                        calendar_due_date_count += int(row[column_name] is not None)
            rows[table_name] = table_rows

        for document in rows["documents"]:
            if not document.get("id") or not document.get("filename") or not document.get("stored_filename"):
                raise RelationalMigrationError("A source document is missing required identifying metadata.")
            if not document.get("processing_status") or not isinstance(document.get("category"), str):
                raise RelationalMigrationError("A source document has invalid status or category metadata.")
            if not isinstance(document.get("description"), str):
                raise RelationalMigrationError("A source document has invalid description metadata.")
            if not isinstance(document.get("extracted_text_length"), int) or document["extracted_text_length"] < 0:
                raise RelationalMigrationError("A source document has invalid extracted-text-length metadata.")
            if any(document.get(column_name) is None for column_name in UTC_EVENT_FIELDS["documents"]):
                raise RelationalMigrationError("A source document is missing a required timestamp.")

        pdf_count, hashes_checked = _document_pdf_matches(
            rows["documents"], pdf_root or source_path.parent
        )
        return SourceSnapshot(
            rows=rows,
            counts=counts,
            pdf_count=pdf_count,
            pdf_hashes_checked=hashes_checked,
            naive_event_timestamp_count=naive_event_count,
            calendar_due_date_count=calendar_due_date_count,
            integrity_result=integrity_result,
            foreign_key_violations=len(fk_violations),
        )
    except sqlite3.Error as error:
        raise RelationalMigrationError("A read-only source validation query failed.") from error
    finally:
        connection.close()


def _check_postgres_engine(target_engine: Engine) -> None:
    if target_engine.dialect.name != "postgresql" or target_engine.dialect.driver != "psycopg":
        raise RelationalMigrationError("DATABASE_URL must target PostgreSQL using psycopg 3.")


def _check_postgres_schema(connection: Connection, expected_database: str) -> None:
    identity = connection.execute(text(
        "SELECT current_database() AS database_name, current_schema() AS schema_name, "
        "current_setting('TimeZone') AS session_timezone"
    )).mappings().one()
    if identity["database_name"] != expected_database:
        raise RelationalMigrationError("The connected PostgreSQL database does not match --expected-database.")
    if identity["schema_name"] != "public":
        raise RelationalMigrationError("The PostgreSQL current schema must be public.")
    if str(identity["session_timezone"]).upper() not in {"UTC", "ETC/UTC", "GMT", "UCT"}:
        raise RelationalMigrationError("The PostgreSQL session timezone must be UTC to preserve due-date calendar values.")
    try:
        _verify_created_schema(connection)
    except Exception as error:
        raise RelationalMigrationError("The PostgreSQL application schema is missing or incompatible.") from error

    access = connection.execute(text("""
        SELECT bool_and(
            table_row.relrowsecurity
            AND (role_row.rolsuper OR role_row.rolbypassrls
                 OR (table_row.relowner = role_row.oid AND NOT table_row.relforcerowsecurity))
            AND has_table_privilege(current_user, table_row.oid, 'SELECT')
            AND has_table_privilege(current_user, table_row.oid, 'INSERT')
            AND has_table_privilege(current_user, table_row.oid, 'UPDATE')
            AND has_table_privilege(current_user, table_row.oid, 'DELETE')
            AND has_sequence_privilege(
                current_user, pg_get_serial_sequence('public.document_summaries', 'id'), 'USAGE'
            )
            AND has_sequence_privilege(
                current_user, pg_get_serial_sequence('public.document_summaries', 'id'), 'UPDATE'
            )
            AND has_sequence_privilege(
                current_user, pg_get_serial_sequence('public.findings', 'id'), 'USAGE'
            )
            AND has_sequence_privilege(
                current_user, pg_get_serial_sequence('public.findings', 'id'), 'UPDATE'
            )
            AND has_sequence_privilege(
                current_user, pg_get_serial_sequence('public.finding_progress', 'id'), 'USAGE'
            )
            AND has_sequence_privilege(
                current_user, pg_get_serial_sequence('public.finding_progress', 'id'), 'UPDATE'
            )
        ) AS can_import
        FROM pg_class table_row
        JOIN pg_namespace namespace ON namespace.oid = table_row.relnamespace
        JOIN pg_roles role_row ON role_row.rolname = current_user
        WHERE namespace.nspname = 'public'
          AND table_row.relname IN (
              'documents', 'document_summaries', 'compliance_controls', 'control_assessments',
              'control_evidence', 'findings', 'finding_evidence', 'finding_progress'
          )
    """)).scalar_one()
    if access is not True:
        raise RelationalMigrationError(
            "The PostgreSQL role must bypass RLS, have SELECT/INSERT/UPDATE/DELETE privileges on all eight tables, and USAGE/UPDATE on generated-ID sequences."
        )


def _destination_counts(connection: Connection) -> dict[str, int]:
    counts = {}
    for table_name in IMPORT_ORDER:
        counts[table_name] = int(connection.execute(text(f'SELECT count(*) FROM public."{table_name}"')).scalar_one())
    return counts


def _check_destination_empty(counts: dict[str, int]) -> None:
    existing = [table_name for table_name, count in counts.items() if count != 0]
    if existing:
        raise RelationalMigrationError(
            "Destination application records already exist in: " + ", ".join(existing) + ". Refusing to merge or overwrite."
        )


def _foreign_key_orphan_counts(connection: Connection) -> dict[str, int]:
    results = {}
    for child, child_column, parent, parent_column in FOREIGN_KEYS:
        statement = text(
            f'SELECT count(*) FROM public."{child}" child '
            f'LEFT JOIN public."{parent}" parent '
            f'ON child."{child_column}" = parent."{parent_column}" '
            f'WHERE child."{child_column}" IS NOT NULL AND parent."{parent_column}" IS NULL'
        )
        results[f"{child}.{child_column}"] = int(connection.execute(statement).scalar_one())
    return results


def _assert_no_foreign_key_orphans(connection: Connection) -> None:
    orphan_counts = _foreign_key_orphan_counts(connection)
    if any(orphan_counts.values()):
        raise RelationalMigrationError("Post-import foreign-key integrity validation failed; transaction rolled back.")


def _lock_destination_tables(connection: Connection) -> None:
    names = ", ".join(f'public."{table_name}"' for table_name in IMPORT_ORDER)
    connection.execute(text(f"LOCK TABLE {names} IN ACCESS EXCLUSIVE MODE"))


def _reset_sequences(connection: Connection) -> None:
    for table_name in SEQUENCE_TABLES:
        connection.execute(text(f"""
            SELECT setval(
                pg_get_serial_sequence('public.{table_name}', 'id'),
                COALESCE(MAX(id), 1),
                COUNT(*) > 0
            )
            FROM public."{table_name}"
        """))


def _assert_counts(actual: dict[str, int], expected: dict[str, int], *, stage: str) -> None:
    if actual != expected:
        raise RelationalMigrationError(f"{stage} row counts do not match the source manifest; transaction rolled back.")


def _verify_document_metadata(connection: Connection, source_documents: list[dict]) -> None:
    columns = ", ".join(f'"{column_name}"' for column_name in DOCUMENT_VALIDATION_COLUMNS)
    statement = text(f'SELECT {columns} FROM public.documents WHERE id = :document_id')
    for source_document in source_documents:
        imported = connection.execute(statement, {"document_id": source_document["id"]}).mappings().one_or_none()
        if imported is None:
            raise RelationalMigrationError("Post-import document metadata validation failed; transaction rolled back.")
        if any(imported[column_name] != source_document[column_name] for column_name in DOCUMENT_VALIDATION_COLUMNS):
            raise RelationalMigrationError("Post-import document metadata validation failed; transaction rolled back.")


def _exception_chain(error: Exception) -> Iterable[BaseException]:
    pending: list[BaseException] = [error]
    seen: set[int] = set()
    while pending:
        current = pending.pop(0)
        if id(current) in seen:
            continue
        seen.add(id(current))
        yield current
        for attribute in ("orig", "__cause__", "__context__"):
            nested = getattr(current, attribute, None)
            if isinstance(nested, BaseException) and id(nested) not in seen:
                pending.append(nested)


def _safe_diagnostic_identifier(value: object) -> str | None:
    if not isinstance(value, str) or len(value) > 128:
        return None
    return value if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_$]*", value) else None


def _postgres_error_diagnostic(
    error: Exception,
    *,
    stage: str,
    affected_table: str | None,
) -> str:
    """Build an allowlisted diagnostic without rendering driver error text or values."""
    sqlstate = None
    constraint = None
    column = None
    table = None
    for candidate in _exception_chain(error):
        candidate_state = getattr(candidate, "sqlstate", None) or getattr(candidate, "pgcode", None)
        if sqlstate is None and isinstance(candidate_state, str) and re.fullmatch(r"[0-9A-Z]{5}", candidate_state):
            sqlstate = candidate_state
        diagnostic = getattr(candidate, "diag", None)
        if diagnostic is not None:
            constraint = constraint or _safe_diagnostic_identifier(getattr(diagnostic, "constraint_name", None))
            column = column or _safe_diagnostic_identifier(getattr(diagnostic, "column_name", None))
            table = table or _safe_diagnostic_identifier(getattr(diagnostic, "table_name", None))

    if sqlstate is None:
        description = "database driver operation failed"
    else:
        descriptions = {
            "08": "connection failure",
            "22": "invalid data for a PostgreSQL column",
            "23": "constraint violation",
            "28": "database authentication or authorization failure",
            "40": "transaction failure",
            "42": "SQL or schema error",
            "53": "database resource limit",
            "55": "database object or lock state error",
        }
        description = descriptions.get(sqlstate[:2], "PostgreSQL rejected the operation")

    known_tables = set(IMPORT_ORDER) | set(SEQUENCE_TABLES)
    if table not in known_tables:
        affected_tables = affected_table.split(", ") if affected_table else []
        if affected_table == "all application tables" or (
            affected_tables and all(name in known_tables for name in affected_tables)
        ):
            table = affected_table
    details = [f"stage {stage}"]
    if table:
        details.append(f"table{'s' if ',' in table or table == 'all application tables' else ''} {table}")
    if sqlstate:
        details.append(f"SQLSTATE {sqlstate}")
    details.append(description)
    if constraint:
        details.append(f"constraint {constraint}")
    if column:
        details.append(f"column {column}")
    return "; ".join(details)


def _check_target_url(target_engine: Engine, expected_host: str, expected_url_user: str) -> None:
    _check_postgres_engine(target_engine)
    configured_host = (target_engine.url.host or "").lower().rstrip(".")
    if not expected_host or configured_host != expected_host.lower().rstrip("."):
        raise RelationalMigrationError("The configured database host does not match --expected-host.")
    if not expected_url_user or target_engine.url.username != expected_url_user:
        raise RelationalMigrationError("The configured database user does not match --expected-url-user.")


def preflight(
    target_engine: Engine,
    snapshot: SourceSnapshot,
    *,
    expected_host: str,
    expected_url_user: str,
    expected_database: str,
) -> dict[str, int]:
    _check_target_url(target_engine, expected_host, expected_url_user)
    try:
        with target_engine.connect() as connection:
            _check_postgres_schema(connection, expected_database)
            counts = _destination_counts(connection)
            _check_destination_empty(counts)
            _assert_no_foreign_key_orphans(connection)
            return counts
    except RelationalMigrationError:
        raise
    except Exception as error:
        raise RelationalMigrationError("PostgreSQL read-only preflight failed; no records were written.") from error


def import_snapshot(
    target_engine: Engine,
    snapshot: SourceSnapshot,
    *,
    confirm_event_timestamps_utc: bool,
    expected_host: str,
    expected_url_user: str,
    expected_database: str,
) -> dict[str, int]:
    _check_target_url(target_engine, expected_host, expected_url_user)
    if snapshot.naive_event_timestamp_count and not confirm_event_timestamps_utc:
        raise RelationalMigrationError(
            "Naive source event timestamps were found. Confirm only the event timestamp fields with --confirm-event-timestamps-utc before execution."
        )
    stage = "opening transaction"
    affected_table: str | None = None
    try:
        with target_engine.begin() as connection:
            stage = "schema and permission validation"
            _check_postgres_schema(connection, expected_database)
            stage = "locking destination tables"
            affected_table = "all application tables"
            _lock_destination_tables(connection)
            stage = "checking destination is empty"
            affected_table = ", ".join(IMPORT_ORDER)
            destination_before = _destination_counts(connection)
            _check_destination_empty(destination_before)
            for table_name in IMPORT_ORDER:
                table_rows = snapshot.rows[table_name]
                if table_rows:
                    stage = "inserting source rows"
                    affected_table = table_name
                    connection.execute(Base.metadata.tables[table_name].insert(), table_rows)
            stage = "validating foreign keys"
            affected_table = ", ".join(sorted({child for child, _, _, _ in FOREIGN_KEYS}))
            _assert_no_foreign_key_orphans(connection)
            stage = "validating row counts"
            affected_table = ", ".join(IMPORT_ORDER)
            destination_after = _destination_counts(connection)
            _assert_counts(destination_after, snapshot.counts, stage="Post-import")
            stage = "validating document metadata"
            affected_table = "documents"
            _verify_document_metadata(connection, snapshot.rows["documents"])
            stage = "resetting generated-ID sequences"
            affected_table = ", ".join(SEQUENCE_TABLES)
            _reset_sequences(connection)
            stage = "committing transaction"
            affected_table = None
        return destination_after
    except RelationalMigrationError as error:
        table_note = f" (table {affected_table})" if affected_table else ""
        raise RelationalMigrationError(
            f"PostgreSQL import stopped during {stage}{table_note}: {error}"
        ) from error
    except Exception as error:
        diagnostic = _postgres_error_diagnostic(error, stage=stage, affected_table=affected_table)
        raise RelationalMigrationError(
            f"PostgreSQL import failed ({diagnostic}); the transaction was rolled back."
        ) from error


def _print_counts(label: str, counts: dict[str, int]) -> None:
    print(label)
    for table_name in IMPORT_ORDER:
        print(f"  {table_name}: {counts[table_name]}")


def _arguments(argv: Iterable[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Preflight or explicitly import the verified ArkSpace SQLite backup into PostgreSQL.")
    parser.add_argument("--expected-host", required=True, help="Exact host name expected in DATABASE_URL.")
    parser.add_argument("--expected-url-user", required=True, help="Exact URL-decoded username expected in DATABASE_URL (never printed).")
    parser.add_argument("--expected-database", required=True, help="Expected current_database() result.")
    parser.add_argument("--execute", action="store_true", help="Perform the one-time PostgreSQL import; omitted means read-only preflight.")
    parser.add_argument(
        "--confirm-event-timestamps-utc",
        action="store_true",
        help="Confirm UTC only for the explicitly listed application event timestamp fields; due_date is handled separately.",
    )
    return parser.parse_args(argv)


def main(argv: Iterable[str] | None = None) -> int:
    args = _arguments(argv)
    if not DATABASE_URL:
        print("Migration stopped: DATABASE_URL is not configured.", file=sys.stderr)
        return 2
    try:
        snapshot = read_source_snapshot(
            DEFAULT_BACKUP,
        )
        print(f"Source integrity: {snapshot.integrity_result}; foreign-key violations: {snapshot.foreign_key_violations}.")
        _print_counts("Source row counts:", snapshot.counts)
        print(f"Backed-up PDFs matched: {snapshot.pdf_count}/{snapshot.counts['documents']}; content hashes checked: {snapshot.pdf_hashes_checked}.")
        print(
            f"UTC event timestamps converted: {snapshot.naive_event_timestamp_count} naive values; "
            f"calendar due dates preserved: {snapshot.calendar_due_date_count}."
        )

        if args.execute:
            destination_counts = import_snapshot(
                engine,
                snapshot,
                confirm_event_timestamps_utc=args.confirm_event_timestamps_utc,
                expected_host=args.expected_host,
                expected_url_user=args.expected_url_user,
                expected_database=args.expected_database,
            )
            _print_counts("Destination row counts after import:", destination_counts)
            print("Post-import foreign-key integrity: passed.")
            print("Relational import completed. No PDF objects or vector records were imported.")
        else:
            destination_counts = preflight(
                engine,
                snapshot,
                expected_host=args.expected_host,
                expected_url_user=args.expected_url_user,
                expected_database=args.expected_database,
            )
            _print_counts("Destination row counts (preflight):", destination_counts)
            print("Destination schema, empty-table, and foreign-key checks: passed.")
            if snapshot.naive_event_timestamp_count and not args.confirm_event_timestamps_utc:
                print("Execution requires --confirm-event-timestamps-utc after reviewing the event timestamp fields.")
            print("Dry-run complete. No records were written; add --execute only for the approved import.")
        return 0
    except RelationalMigrationError as error:
        print(f"Migration stopped: {error}", file=sys.stderr)
        return 2
    except Exception:
        # SQLAlchemy/driver exceptions can include connection details; suppress them.
        print("Migration failed; database details were suppressed. Check the target securely; no credentials were printed.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
