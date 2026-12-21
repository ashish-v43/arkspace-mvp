"""One-time, guarded initialization of ArkSpace's relational PostgreSQL schema.

This module imports SQLAlchemy metadata directly. It does not import or run the
FastAPI application lifespan, seed compliance controls, or initialize vectors.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Iterable

from sqlalchemy import Engine, UniqueConstraint, inspect, text
from sqlalchemy.engine import Connection

from app.config import DATABASE_URL
from app.database.database import Base, engine
from app.database import models as _models  # noqa: F401 - register all ORM tables

APPLICATION_TABLES = frozenset({
    "documents",
    "document_summaries",
    "compliance_controls",
    "control_assessments",
    "control_evidence",
    "findings",
    "finding_evidence",
    "finding_progress",
})


class SchemaInitializationError(RuntimeError):
    """A safe precondition or metadata verification failed."""


def _configured_target(engine: Engine, expected_host: str, expected_url_user: str) -> None:
    if engine.dialect.name != "postgresql" or engine.dialect.driver != "psycopg":
        raise SchemaInitializationError("Schema initialization requires PostgreSQL with psycopg 3.")
    configured_host = (engine.url.host or "").lower().rstrip(".")
    if not expected_host or configured_host != expected_host.lower().rstrip("."):
        raise SchemaInitializationError("The configured database host does not match --expected-host.")
    if not expected_url_user or engine.url.username != expected_url_user:
        raise SchemaInitializationError("The configured database user does not match --expected-url-user.")
    metadata_names = frozenset(table.name for table in Base.metadata.sorted_tables)
    if metadata_names != APPLICATION_TABLES:
        raise SchemaInitializationError("The registered SQLAlchemy metadata does not match the eight-table initialization allowlist.")


def _check_database_identity(connection: Connection, expected_database: str) -> None:
    identity = connection.execute(text("""
        SELECT current_database() AS database_name, current_schema() AS schema_name
    """)).mappings().one()
    if identity["database_name"] != expected_database:
        raise SchemaInitializationError("The connected database does not match --expected-database.")
    if identity["schema_name"] != "public":
        raise SchemaInitializationError("The current PostgreSQL schema must be public.")


def _check_application_schema_empty(connection: Connection) -> None:
    has_relations = connection.execute(text("""
        SELECT EXISTS (
            SELECT 1
            FROM pg_class relation
            JOIN pg_namespace namespace ON namespace.oid = relation.relnamespace
            WHERE namespace.nspname = 'public'
              AND relation.relkind IN ('r', 'p', 'v', 'm', 'f', 'S', 'c')
              AND NOT EXISTS (
                  SELECT 1 FROM pg_depend dependency
                  WHERE dependency.classid = 'pg_class'::regclass
                    AND dependency.objid = relation.oid
                    AND dependency.deptype = 'e'
              )
        ) AS has_non_extension_relations
    """)).scalar_one()
    if has_relations:
        raise SchemaInitializationError(
            "The public application schema is not empty; no tables were created."
        )


def _expected_foreign_keys(table) -> set[tuple[tuple[str, ...], str, str, tuple[str, ...], str | None]]:
    return {
        (
            (foreign_key.parent.name,),
            foreign_key.column.table.schema or "public",
            foreign_key.column.table.name,
            (foreign_key.column.name,),
            (foreign_key.ondelete or "").upper() or None,
        )
        for foreign_key in table.foreign_keys
    }


def _actual_foreign_keys(inspector, table_name: str) -> set[tuple[tuple[str, ...], str, str, tuple[str, ...], str | None]]:
    keys = inspector.get_foreign_keys(table_name, schema="public")
    return {
        (
            tuple(key["constrained_columns"] or ()),
            key.get("referred_schema") or "public",
            key["referred_table"],
            tuple(key["referred_columns"] or ()),
            str((key.get("options") or {}).get("ondelete") or "").upper() or None,
        )
        for key in keys
    }


def _expected_indexes(table) -> set[tuple[str, tuple[str, ...], bool]]:
    return {
        (index.name, tuple(column.name for column in index.columns), bool(index.unique))
        for index in table.indexes
    }


def _actual_indexes(inspector, table_name: str) -> set[tuple[str, tuple[str, ...], bool]]:
    return {
        (index["name"], tuple(index["column_names"] or ()), bool(index["unique"]))
        for index in inspector.get_indexes(table_name, schema="public")
    }


def _verify_created_schema(connection: Connection) -> None:
    inspector = inspect(connection)
    actual_tables = set(inspector.get_table_names(schema="public"))
    missing_tables = APPLICATION_TABLES - actual_tables
    if missing_tables:
        raise SchemaInitializationError("Schema verification failed: one or more application tables are missing.")

    for table_name in APPLICATION_TABLES:
        model_table = Base.metadata.tables[table_name]
        actual_columns = {column["name"] for column in inspector.get_columns(table_name, schema="public")}
        expected_columns = {column.name for column in model_table.columns}
        if actual_columns != expected_columns:
            raise SchemaInitializationError(f"Schema verification failed for public.{table_name}: column mismatch.")

        primary_key = inspector.get_pk_constraint(table_name, schema="public")
        expected_primary_key = tuple(column.name for column in model_table.primary_key.columns)
        actual_primary_key = tuple(primary_key.get("constrained_columns") or ())
        if actual_primary_key != expected_primary_key:
            raise SchemaInitializationError(f"Schema verification failed for public.{table_name}: primary-key mismatch.")

        if _actual_foreign_keys(inspector, table_name) != _expected_foreign_keys(model_table):
            raise SchemaInitializationError(f"Schema verification failed for public.{table_name}: foreign-key mismatch.")

        expected_unique_constraints = {
            tuple(column.name for column in constraint.columns)
            for constraint in model_table.constraints
            if isinstance(constraint, UniqueConstraint)
        }
        actual_unique_constraints = {
            tuple(constraint["column_names"] or ())
            for constraint in inspector.get_unique_constraints(table_name, schema="public")
        }
        if not expected_unique_constraints.issubset(actual_unique_constraints):
            raise SchemaInitializationError(f"Schema verification failed for public.{table_name}: unique-constraint mismatch.")

        actual_indexes = _actual_indexes(inspector, table_name)
        if not _expected_indexes(model_table).issubset(actual_indexes):
            raise SchemaInitializationError(f"Schema verification failed for public.{table_name}: index mismatch.")


def initialize_empty_schema(
    target_engine: Engine,
    *,
    expected_host: str,
    expected_url_user: str,
    expected_database: str,
) -> None:
    """Create and verify all eight relational tables atomically on an empty target."""
    _configured_target(target_engine, expected_host, expected_url_user)
    if not expected_database:
        raise SchemaInitializationError("--expected-database must not be empty.")

    # PostgreSQL DDL is transactional. All identity/emptiness checks, create_all,
    # and verification use this connection; any error rolls the transaction back.
    with target_engine.begin() as connection:
        _check_database_identity(connection, expected_database)
        _check_application_schema_empty(connection)
        Base.metadata.create_all(bind=connection, checkfirst=True)
        _verify_created_schema(connection)


def _arguments(argv: Iterable[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Initialize ArkSpace relational tables on an explicitly confirmed empty PostgreSQL database.")
    parser.add_argument("--expected-host", required=True, help="Exact host name expected in DATABASE_URL.")
    parser.add_argument("--expected-url-user", required=True, help="Exact username expected in DATABASE_URL (never printed).")
    parser.add_argument("--expected-database", required=True, help="Expected current_database() result.")
    return parser.parse_args(argv)


def main(argv: Iterable[str] | None = None) -> int:
    args = _arguments(argv)
    if not DATABASE_URL:
        print("Schema initialization failed: DATABASE_URL is not configured.", file=sys.stderr)
        return 2
    try:
        initialize_empty_schema(
            engine,
            expected_host=args.expected_host,
            expected_url_user=args.expected_url_user,
            expected_database=args.expected_database,
        )
    except SchemaInitializationError as error:
        print(f"Schema initialization stopped: {error}", file=sys.stderr)
        return 2
    except Exception:
        # Driver exceptions may include deployment details; never print them.
        print("Schema initialization failed; database error details were not printed.", file=sys.stderr)
        return 2
    print("Initialized and verified the eight ArkSpace relational tables in public.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
