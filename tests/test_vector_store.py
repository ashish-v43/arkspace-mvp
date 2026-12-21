from __future__ import annotations

import unittest
from pathlib import Path
from contextlib import AbstractContextManager
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from app.services import vector_store
from app.services.vector_store import PgVectorStore, QdrantVectorStore, VectorPoint


def point(point_id="00000000-0000-0000-0000-000000000001", document_id="doc-1", value=0.25):
    return VectorPoint(point_id, document_id, "policy.pdf", 2, "page-2-chunk-1", "synthetic evidence", [value] * 384)


class Savepoint(AbstractContextManager):
    def __init__(self):
        self.rolled_back = False

    def __enter__(self):
        return self

    def __exit__(self, exc_type, _exc, _traceback):
        self.rolled_back = exc_type is not None
        return False


class RecordingSession:
    def __init__(self, *, fail_on_execute=None, rows=()):
        self.savepoint = Savepoint()
        self.calls = []
        self.fail_on_execute = fail_on_execute
        self.rows = list(rows)

    def begin_nested(self):
        return self.savepoint

    def execute(self, statement, params=None):
        self.calls.append((str(statement), params))
        if self.fail_on_execute == len(self.calls):
            raise RuntimeError("synthetic insert failure")
        result = Mock()
        result.mappings.return_value = self.rows
        return result


class VectorStoreSelectionTests(unittest.TestCase):
    def tearDown(self):
        vector_store.get_vector_store.cache_clear()

    def test_qdrant_is_default_and_pgvector_is_selectable(self):
        vector_store.get_vector_store.cache_clear()
        with patch.object(vector_store, "VECTOR_STORE", "qdrant"):
            self.assertIsInstance(vector_store.get_vector_store(), QdrantVectorStore)
        vector_store.get_vector_store.cache_clear()
        fake_engine = SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))
        with patch.object(vector_store, "VECTOR_STORE", "pgvector"), \
             patch.object(vector_store, "DATABASE_URL", "postgresql+psycopg://test"), \
             patch.object(vector_store, "engine", fake_engine):
            self.assertIsInstance(vector_store.get_vector_store(), PgVectorStore)

    def test_pgvector_requires_postgresql_and_psycopg(self):
        with patch.object(vector_store, "DATABASE_URL", "sqlite:///test.db"):
            with self.assertRaisesRegex(RuntimeError, "requires a PostgreSQL"):
                PgVectorStore(SimpleNamespace(dialect=SimpleNamespace(name="sqlite")))


class PgVectorAdapterTests(unittest.TestCase):
    def setUp(self):
        self.engine = Mock()
        self.engine.dialect.name = "postgresql"
        self.engine.dialect.identifier_preparer.quote.side_effect = lambda value: value
        with patch.object(vector_store, "DATABASE_URL", "postgresql+psycopg://test"):
            self.store = PgVectorStore(self.engine)

    def test_reindex_replaces_only_target_document_and_preserves_point_metadata(self):
        db = RecordingSession()
        self.store.upsert_document(db, "doc-1", [point(), point("00000000-0000-0000-0000-000000000002")])

        self.assertEqual(len(db.calls), 2)
        self.assertIn("DELETE FROM arkspace_document_chunks WHERE document_id", db.calls[0][0])
        self.assertIn("CAST(:embedding AS extensions.vector(384))", db.calls[1][0])
        inserted = db.calls[1][1]
        self.assertEqual([row["point_id"] for row in inserted], [
            "00000000-0000-0000-0000-000000000001", "00000000-0000-0000-0000-000000000002"
        ])
        self.assertEqual(inserted[0]["document_id"], "doc-1")
        self.assertEqual(inserted[0]["filename"], "policy.pdf")
        self.assertEqual(inserted[0]["page_number"], 2)
        self.assertEqual(inserted[0]["chunk_id"], "page-2-chunk-1")

    def test_failed_replacement_rolls_back_savepoint(self):
        db = RecordingSession(fail_on_execute=2)
        with self.assertRaisesRegex(RuntimeError, "synthetic insert failure"):
            self.store.upsert_document(db, "doc-1", [point()])
        self.assertTrue(db.savepoint.rolled_back)

    def test_mismatched_point_is_rejected_before_any_vectors_are_deleted(self):
        db = RecordingSession()
        with self.assertRaisesRegex(ValueError, "must belong to the document"):
            self.store.upsert_document(db, "doc-1", [point(document_id="doc-2")])
        self.assertEqual(db.calls, [])
        self.assertFalse(db.savepoint.rolled_back)

    def test_search_converts_cosine_distance_and_applies_threshold_and_scope(self):
        row = {
            "id": "point-1", "document_id": "doc-1", "filename": "policy.pdf",
            "page_number": 2, "chunk_id": "page-2-chunk-1", "text": "synthetic", "score": 0.8,
        }
        db = RecordingSession(rows=[row])
        matches = self.store.search(db, [0.1] * 384, limit=12, score_threshold=0.35, document_ids={"doc-1"})

        query, params = db.calls[0]
        self.assertIn("embedding OPERATOR(extensions.<=>) CAST(:query_vector AS extensions.vector(384))", query)
        self.assertIn("ORDER BY embedding OPERATOR(extensions.<=>)", query)
        self.assertEqual(params["maximum_distance"], 0.65)
        self.assertEqual(params["candidate_limit"], 12)
        self.assertEqual(params["document_ids"], ["doc-1"])
        self.assertAlmostEqual(matches[0].score, 0.8)
        self.assertEqual(matches[0].payload["page_number"], 2)

    def test_empty_document_scope_does_not_query(self):
        db = RecordingSession()
        self.assertEqual(self.store.search(db, [0.0] * 384, limit=12, score_threshold=0.35, document_ids=set()), [])
        self.assertEqual(db.calls, [])

    def test_document_delete_is_idempotent_sql_and_requires_session(self):
        db = RecordingSession()
        self.store.delete_document_vectors(db, "doc-1")
        self.store.delete_document_vectors(db, "doc-1")
        self.assertEqual(len(db.calls), 2)
        self.assertTrue(all("DELETE FROM arkspace_document_chunks WHERE document_id" in sql for sql, _ in db.calls))
        with self.assertRaisesRegex(RuntimeError, "database session is required"):
            self.store.delete_document_vectors(None, "doc-1")

    def test_initialize_checks_extension_table_columns_and_dimension_without_ddl(self):
        connection = Mock()
        connection.execute.side_effect = [
            Mock(scalar_one_or_none=Mock(return_value="extensions")),
            Mock(scalar_one=Mock(return_value=True)),
            Mock(scalars=Mock(return_value=["id", "document_id", "filename", "page_number", "chunk_id", "text", "embedding"])),
            Mock(scalar_one_or_none=Mock(return_value="vector(384)")),
            Mock(mappings=Mock(return_value=Mock(one=Mock(return_value={
                "id_is_uuid": True,
                "has_id_primary_key": True,
                "has_document_cascade_foreign_key": True,
                "has_document_chunk_unique_constraint": True,
                "has_document_id_index": True,
                "has_row_level_security": True,
                "backend_role_can_access_table": True,
            })))),
        ]
        context = MagicMock()
        context.__enter__.return_value = connection
        self.engine.connect.return_value = context
        self.store.initialize()
        statements = [str(call.args[0]) for call in connection.execute.call_args_list]
        self.assertEqual(len(statements), 5)
        self.assertFalse(any("CREATE " in statement or "ALTER " in statement or "DROP " in statement for statement in statements))

    def test_initialize_rejects_each_invalid_schema_invariant_without_modification(self):
        valid = {
            "id_is_uuid": True,
            "has_id_primary_key": True,
            "has_document_cascade_foreign_key": True,
            "has_document_chunk_unique_constraint": True,
            "has_document_id_index": True,
            "has_row_level_security": True,
            "backend_role_can_access_table": True,
        }
        invalid_cases = [
            ("id_is_uuid", "UUID primary key"),
            ("has_id_primary_key", "UUID primary key"),
            ("has_document_cascade_foreign_key", "ON DELETE CASCADE"),
            ("has_document_chunk_unique_constraint", r"unique \(document_id, chunk_id\)"),
            ("has_document_id_index", "document ID index"),
            ("has_row_level_security", "row-level security"),
            ("backend_role_can_access_table", "backend role RLS bypass and SELECT/INSERT/DELETE privileges"),
        ]
        for invalid_field, expected_error in invalid_cases:
            with self.subTest(invalid_field=invalid_field):
                connection = Mock()
                checks = {**valid, invalid_field: False}
                connection.execute.side_effect = [
                    Mock(scalar_one_or_none=Mock(return_value="custom_vectors")),
                    Mock(scalar_one=Mock(return_value=True)),
                    Mock(scalars=Mock(return_value=["id", "document_id", "filename", "page_number", "chunk_id", "text", "embedding"])),
                    Mock(scalar_one_or_none=Mock(return_value="vector(384)")),
                    Mock(mappings=Mock(return_value=Mock(one=Mock(return_value=checks)))),
                ]
                context = MagicMock()
                context.__enter__.return_value = connection
                self.engine.connect.return_value = context
                with self.assertRaisesRegex(RuntimeError, expected_error):
                    self.store.initialize()
                self.assertEqual(len(connection.execute.call_args_list), 5)

        connection = Mock()
        connection.execute.side_effect = [
            Mock(scalar_one_or_none=Mock(return_value="custom_vectors")),
            Mock(scalar_one=Mock(return_value=True)),
            Mock(scalars=Mock(return_value=["id", "document_id", "filename", "page_number", "chunk_id", "text", "embedding"])),
            Mock(scalar_one_or_none=Mock(return_value="vector(256)")),
        ]
        context = MagicMock()
        context.__enter__.return_value = connection
        self.engine.connect.return_value = context
        with self.assertRaisesRegex(RuntimeError, r"vector\(384\)"):
            self.store.initialize()
        self.assertEqual(len(connection.execute.call_args_list), 4)

    def test_cached_store_retains_non_default_extension_schema_across_lifecycle(self):
        engine = Mock()
        engine.dialect.name = "postgresql"
        engine.dialect.identifier_preparer.quote.side_effect = lambda value: value
        connection = Mock()
        connection.execute.side_effect = [
            Mock(scalar_one_or_none=Mock(return_value="arkspace_vectors")),
            Mock(scalar_one=Mock(return_value=True)),
            Mock(scalars=Mock(return_value=["id", "document_id", "filename", "page_number", "chunk_id", "text", "embedding"])),
            Mock(scalar_one_or_none=Mock(return_value="vector(384)")),
            Mock(mappings=Mock(return_value=Mock(one=Mock(return_value={
                "id_is_uuid": True,
                "has_id_primary_key": True,
                "has_document_cascade_foreign_key": True,
                "has_document_chunk_unique_constraint": True,
                "has_document_id_index": True,
                "has_row_level_security": True,
                "backend_role_can_access_table": True,
            })))),
        ]
        context = MagicMock()
        context.__enter__.return_value = connection
        engine.connect.return_value = context
        vector_store.get_vector_store.cache_clear()
        try:
            with patch.object(vector_store, "VECTOR_STORE", "pgvector"), \
                 patch.object(vector_store, "DATABASE_URL", "postgresql+psycopg://test"), \
                 patch.object(vector_store, "engine", engine):
                store = vector_store.get_vector_store()
                store.initialize()
                self.assertIs(store, vector_store.get_vector_store())
                db = RecordingSession()
                store.upsert_document(db, "doc-1", [point()])
                store.search(db, [0.1] * 384, limit=12, score_threshold=0.35)
                store.delete_document_vectors(db, "doc-1")

                self.assertIn("arkspace_vectors.vector(384)", db.calls[1][0])
                self.assertIn("OPERATOR(arkspace_vectors.<=>)", db.calls[2][0])
                self.assertIn("DELETE FROM arkspace_document_chunks", db.calls[3][0])
        finally:
            vector_store.get_vector_store.cache_clear()


class PgVectorMigrationTests(unittest.TestCase):
    def test_migration_is_explicit_additive_and_uses_384_dimensions(self):
        path = Path(__file__).parents[1] / "backend" / "migrations" / "001_add_document_chunks_pgvector.sql"
        sql = path.read_text(encoding="utf-8").upper()
        self.assertIn("CREATE TABLE IF NOT EXISTS", sql)
        self.assertIn("VECTOR(384)", sql)
        self.assertIn("DOCUMENT_ID VARCHAR(36)", sql)
        self.assertIn("ENABLE ROW LEVEL SECURITY", sql)
        self.assertNotIn("CREATE POLICY", sql)
        self.assertIn("BYPASSRLS", sql)
        self.assertNotRegex(sql, r"(?m)^\s*DROP\b|^\s*DELETE\b")


class QdrantAdapterRegressionTests(unittest.TestCase):
    def test_upsert_keeps_uuid_payload_and_cosine_collection(self):
        client = Mock()
        with patch("app.services.indexing_service.get_qdrant_client", return_value=client), \
             patch("app.services.indexing_service._ensure_collection") as ensure:
            QdrantVectorStore().upsert_document(None, "doc-1", [point()])

        ensure.assert_called_once_with(client, 384)
        client.delete.assert_called_once()
        args = client.upsert.call_args.kwargs
        self.assertEqual(args["collection_name"], vector_store.QDRANT_COLLECTION)
        self.assertEqual(args["points"][0].id, "00000000-0000-0000-0000-000000000001")
        self.assertEqual(args["points"][0].payload["document_id"], "doc-1")
        self.assertEqual(args["points"][0].payload["page_number"], 2)

    def test_search_preserves_qdrant_threshold_limit_and_document_filter(self):
        client = Mock()
        client.collection_exists.return_value = True
        client.query_points.return_value.points = [SimpleNamespace(id="id", payload={"document_id":"doc-1"}, score=0.7)]
        with patch("app.services.indexing_service.get_qdrant_client", return_value=client):
            matches = QdrantVectorStore().search(None, [0.1] * 384, limit=12, score_threshold=0.35, document_ids={"doc-1"})
        call = client.query_points.call_args.kwargs
        self.assertEqual(call["limit"], 12)
        self.assertEqual(call["score_threshold"], 0.35)
        self.assertEqual(call["query_filter"].must[0].match.any, ["doc-1"])
        self.assertEqual(matches[0].score, 0.7)


if __name__ == "__main__":
    unittest.main()
