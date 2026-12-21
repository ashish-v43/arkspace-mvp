from __future__ import annotations

import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from sqlalchemy import UniqueConstraint

from app import schema_init


class FakeConnection:
    def __init__(self, *, database="arkspace", current_schema="public", has_relations=False):
        self.database = database
        self.current_schema = current_schema
        self.has_relations = has_relations
        self.statements = []

    def execute(self, statement):
        sql = str(statement)
        self.statements.append(sql)
        result = Mock()
        if "current_database()" in sql:
            result.mappings.return_value.one.return_value = {
                "database_name": self.database,
                "schema_name": self.current_schema,
            }
        else:
            result.scalar_one.return_value = self.has_relations
        return result


class FakeEngine:
    def __init__(self, *, dialect="postgresql", driver="psycopg", host="db.example", user="arkspace_owner", connection=None):
        self.dialect = SimpleNamespace(name=dialect, driver=driver)
        self.url = SimpleNamespace(host=host, username=user)
        self.connection = connection or FakeConnection()
        self.transaction_entered = False

    def begin(self):
        engine = self

        class Transaction:
            def __enter__(self):
                engine.transaction_entered = True
                return engine.connection

            def __exit__(self, exc_type, exc, traceback):
                return False

        return Transaction()


class MetadataInspector:
    def get_table_names(self, *, schema):
        return list(schema_init.APPLICATION_TABLES)

    def get_columns(self, table_name, *, schema):
        return [{"name": column.name} for column in schema_init.Base.metadata.tables[table_name].columns]

    def get_pk_constraint(self, table_name, *, schema):
        table = schema_init.Base.metadata.tables[table_name]
        return {"constrained_columns": [column.name for column in table.primary_key.columns]}

    def get_foreign_keys(self, table_name, *, schema):
        table = schema_init.Base.metadata.tables[table_name]
        return [
            {
                "constrained_columns": [foreign_key.parent.name],
                "referred_table": foreign_key.column.table.name,
                "referred_columns": [foreign_key.column.name],
                "options": {"ondelete": foreign_key.ondelete} if foreign_key.ondelete else {},
            }
            for foreign_key in table.foreign_keys
        ]

    def get_unique_constraints(self, table_name, *, schema):
        table = schema_init.Base.metadata.tables[table_name]
        return [
            {"column_names": [column.name for column in constraint.columns]}
            for constraint in table.constraints
            if isinstance(constraint, UniqueConstraint)
        ]

    def get_indexes(self, table_name, *, schema):
        table = schema_init.Base.metadata.tables[table_name]
        return [
            {
                "name": index.name,
                "column_names": [column.name for column in index.columns],
                "unique": index.unique,
            }
            for index in table.indexes
        ]


class SchemaInitializationTests(unittest.TestCase):
    def test_expected_table_allowlist_matches_model_metadata(self):
        self.assertEqual(
            schema_init.APPLICATION_TABLES,
            frozenset(schema_init.Base.metadata.tables),
        )

    def test_rejects_wrong_target_host_user_or_database_before_table_creation(self):
        engine = FakeEngine(host="expected.host", user="expected_user")
        for host, user, database in [
            ("other.host", "expected_user", "arkspace"),
            ("expected.host", "other_user", "arkspace"),
            ("expected.host", "expected_user", "other_database"),
        ]:
            with self.subTest(host=host, user=user, database=database), \
                 patch.object(schema_init.Base.metadata, "create_all") as create_all, \
                 patch.object(schema_init, "inspect", return_value=MetadataInspector()):
                with self.assertRaises(schema_init.SchemaInitializationError):
                    schema_init.initialize_empty_schema(
                        engine,
                        expected_host=host,
                        expected_url_user=user,
                        expected_database=database,
                    )
                create_all.assert_not_called()

    def test_rejects_non_postgresql_without_connecting(self):
        engine = FakeEngine(dialect="sqlite", driver="pysqlite")
        with self.assertRaisesRegex(schema_init.SchemaInitializationError, "PostgreSQL"):
            schema_init.initialize_empty_schema(
                engine,
                expected_host="db.example",
                expected_url_user="arkspace_owner",
                expected_database="arkspace",
            )
        self.assertFalse(engine.transaction_entered)

    def test_nonempty_public_schema_is_rejected_before_create_all(self):
        engine = FakeEngine(connection=FakeConnection(has_relations=True))
        with patch.object(schema_init.Base.metadata, "create_all") as create_all, \
             patch.object(schema_init, "inspect", return_value=MetadataInspector()):
            with self.assertRaisesRegex(schema_init.SchemaInitializationError, "not empty"):
                schema_init.initialize_empty_schema(
                    engine,
                    expected_host="db.example",
                    expected_url_user="arkspace_owner",
                    expected_database="arkspace",
                )
            create_all.assert_not_called()

    def test_non_extension_composite_relation_is_rejected_before_create_all(self):
        engine = FakeEngine(connection=FakeConnection(has_relations=True))
        with patch.object(schema_init.Base.metadata, "create_all") as create_all, \
             patch.object(schema_init, "inspect", return_value=MetadataInspector()):
            with self.assertRaisesRegex(schema_init.SchemaInitializationError, "not empty"):
                schema_init.initialize_empty_schema(
                    engine,
                    expected_host="db.example",
                    expected_url_user="arkspace_owner",
                    expected_database="arkspace",
                )
            create_all.assert_not_called()
        empty_check_sql = engine.connection.statements[1]
        self.assertIn("relation.relkind IN ('r', 'p', 'v', 'm', 'f', 'S', 'c')", empty_check_sql)
        self.assertIn("dependency.deptype = 'e'", empty_check_sql)

    def test_creation_and_metadata_verification_use_one_guarded_transaction(self):
        engine = FakeEngine()
        with patch.object(schema_init.Base.metadata, "create_all") as create_all, \
             patch.object(schema_init, "inspect", return_value=MetadataInspector()):
            schema_init.initialize_empty_schema(
                engine,
                expected_host="db.example",
                expected_url_user="arkspace_owner",
                expected_database="arkspace",
            )
        self.assertTrue(engine.transaction_entered)
        create_all.assert_called_once_with(bind=engine.connection, checkfirst=True)
        self.assertEqual(len(engine.connection.statements), 2)

    def test_relational_rls_migration_is_additive_and_has_no_client_policies(self):
        migration = Path(__file__).parents[1] / "backend" / "migrations" / "enable_relational_tables_rls.sql"
        sql = migration.read_text(encoding="utf-8").lower()
        for table_name in schema_init.APPLICATION_TABLES:
            self.assertIn(f"alter table public.{table_name} enable row level security", sql)
        self.assertNotIn("create policy", sql)
        self.assertNotRegex(sql, r"(?is)^\s*alter\s+table[^;]*\bforce\s+row\s+level\s+security")
        self.assertNotRegex(sql, r"(?m)^\s*(drop|delete|truncate)\b")

    def test_initializer_source_does_not_invoke_application_startup_or_seed_controls(self):
        source = Path(schema_init.__file__).read_text(encoding="utf-8")
        self.assertNotIn("app.main", source)
        self.assertNotIn("seed_controls", source)
        self.assertNotIn("create_tables()", source)


if __name__ == "__main__":
    unittest.main()
