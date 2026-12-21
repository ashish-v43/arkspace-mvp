from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import patch

from app import migrate_qdrant_to_pgvector as migration


DOC_A = "00000000-0000-0000-0000-000000000001"
DOC_B = "00000000-0000-0000-0000-000000000002"


def raw_export_points():
    points = []
    for index in range(migration.EXPECTED_POINT_COUNT):
        document_id = DOC_A if index < 16 else DOC_B
        point_id = str(uuid.UUID(int=index + 1))
        points.append({
            "id": point_id,
            "payload": {
                "document_id": document_id,
                "filename": f"document-{1 if document_id == DOC_A else 2}.pdf",
                "page_number": index + 1,
                "chunk_id": f"chunk-{index}",
                "text": f"synthetic chunk {index}",
            },
            "vector": [float(index + 1) / 1000.0] * migration.VECTOR_DIMENSION,
        })
    return points


class FakeResult:
    def __init__(self, rows=None, scalar=None):
        self.rows = rows or []
        self.scalar = scalar

    def mappings(self):
        return self

    def all(self):
        return self.rows

    def scalars(self):
        return iter(self.rows)

    def __iter__(self):
        return iter(self.rows)

    def scalar_one(self):
        return self.scalar


def destination_row(point):
    return {
        "point_id": point.point_id,
        "document_id": point.document_id,
        "filename": point.filename,
        "page_number": point.page_number,
        "chunk_id": point.chunk_id,
        "text": point.text,
        "vector_text": json.dumps(point.vector),
    }


class FakeConnection:
    def __init__(self, *, documents=None, destination=None, fail_on_insert=False):
        self.documents = list(documents or [DOC_A, DOC_B])
        self.destination = list(destination or [])
        self.insert_count = 0
        self.fail_on_insert = fail_on_insert

    def execute(self, statement, parameters=None):
        sql = str(statement)
        if "LOCK TABLE public.arkspace_document_chunks" in sql:
            return FakeResult()
        if "SELECT id FROM public.documents" in sql:
            return FakeResult(rows=self.documents)
        if "SELECT count(*) FROM public.arkspace_document_chunks" in sql:
            return FakeResult(scalar=len(self.destination))
        if "SELECT id::text AS point_id" in sql:
            return FakeResult(rows=self.destination)
        if "LEFT JOIN public.documents" in sql:
            return FakeResult(scalar=0)
        if "INSERT INTO public.arkspace_document_chunks" in sql:
            if self.fail_on_insert:
                raise RuntimeError("synthetic insert failure; private fixture value")
            for item in parameters:
                self.destination.append({
                    "point_id": item["point_id"],
                    "document_id": item["document_id"],
                    "filename": item["filename"],
                    "page_number": item["page_number"],
                    "chunk_id": item["chunk_id"],
                    "text": item["text"],
                    "vector_text": item["embedding"],
                })
                self.insert_count += 1
            return FakeResult()
        raise AssertionError("Unexpected SQL in offline migration test.")


class FakeTransaction:
    def __init__(self, connection):
        self.connection = connection
        self.committed = False
        self.rolled_back = False

    def __enter__(self):
        return self.connection

    def __exit__(self, exc_type, _exc, _traceback):
        self.committed = exc_type is None
        self.rolled_back = exc_type is not None
        return False


class FakeEngine:
    def __init__(self, connection):
        self.connection = connection
        self.transaction = FakeTransaction(connection)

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


class FakeVectorStore:
    def __init__(self):
        self.initialized = False

    def initialize(self):
        self.initialized = True

    def _qualified_vector_type(self):
        return '"extensions".vector(384)'

    def _qualified_cosine_operator(self):
        return 'OPERATOR("extensions".<=>)'


class QdrantToPgvectorMigrationTests(unittest.TestCase):
    def test_valid_31_point_export_preserves_uuid_payload_and_float32_values(self):
        raw = raw_export_points()
        points = migration.validate_export_data(raw)
        self.assertEqual(len(points), 31)
        self.assertEqual(points[0].point_id, raw[0]["id"])
        self.assertEqual(points[0].payload(), raw[0]["payload"])
        self.assertEqual(len(points[0].vector), 384)
        migration.validate_document_coverage(points, {DOC_A, DOC_B})

    def test_read_export_refuses_a_file_that_differs_from_the_reviewed_hash(self):
        with TemporaryDirectory() as directory:
            altered = Path(directory) / "qdrant-export.json"
            altered.write_text("[]", encoding="utf-8")
            with self.assertRaisesRegex(migration.VectorMigrationError, "SHA-256"):
                migration.read_export(altered)

    def test_rejects_invalid_vector_dimensions(self):
        raw = raw_export_points()
        raw[0]["vector"] = raw[0]["vector"][:-1]
        with self.assertRaisesRegex(migration.VectorMigrationError, "exactly 384"):
            migration.validate_export_data(raw)

    def test_rejects_non_finite_vector_values(self):
        raw = raw_export_points()
        raw[0]["vector"][0] = float("nan")
        with self.assertRaisesRegex(migration.VectorMigrationError, "non-finite"):
            migration.validate_export_data(raw)

    def test_rejects_duplicate_point_ids(self):
        raw = raw_export_points()
        raw[1]["id"] = raw[0]["id"]
        with self.assertRaisesRegex(migration.VectorMigrationError, "duplicate point IDs"):
            migration.validate_export_data(raw)

    def test_rejects_missing_payload_fields(self):
        raw = raw_export_points()
        del raw[0]["payload"]["text"]
        with self.assertRaisesRegex(migration.VectorMigrationError, "missing required fields"):
            migration.validate_export_data(raw)

    def test_rejects_duplicate_document_chunk_pairs(self):
        raw = raw_export_points()
        raw[1]["payload"]["chunk_id"] = raw[0]["payload"]["chunk_id"]
        with self.assertRaisesRegex(migration.VectorMigrationError, "duplicate document/chunk"):
            migration.validate_export_data(raw)

    def test_rejects_unknown_or_missing_postgres_document_ids(self):
        points = migration.validate_export_data(raw_export_points())
        with self.assertRaisesRegex(migration.VectorMigrationError, "do not exactly match"):
            migration.validate_document_coverage(points, {DOC_A, "00000000-0000-0000-0000-000000000003"})

    def test_existing_matching_rows_are_skipped(self):
        points = migration.validate_export_data(raw_export_points())
        destination = {point.point_id: point for point in points}
        missing, matching = migration._find_missing_points(points, destination)
        self.assertEqual(missing, [])
        self.assertEqual(matching, 31)

    def test_execution_skips_all_matching_destination_rows(self):
        points = migration.validate_export_data(raw_export_points())
        connection = FakeConnection(destination=[destination_row(point) for point in points])
        engine = FakeEngine(connection)
        with patch.object(migration, "_check_retrieval_parity"):
            result = migration.execute_migration(engine, FakeVectorStore(), points)
        self.assertTrue(engine.transaction.committed)
        self.assertEqual(connection.insert_count, 0)
        self.assertEqual(result.matching_points, 31)
        self.assertEqual(result.missing_points, 0)

    def test_empty_destination_preflight_is_read_only_and_defers_parity(self):
        points = migration.validate_export_data(raw_export_points())
        connection = FakeConnection()
        engine = FakeEngine(connection)
        vector_store = FakeVectorStore()
        with patch.object(migration, "_check_retrieval_parity") as parity:
            result = migration.preflight(engine, vector_store, points)
        self.assertEqual(result.destination_points, 0)
        self.assertEqual(result.missing_points, 31)
        self.assertEqual(result.retrieval_parity, "deferred until all source points are present")
        self.assertEqual(connection.insert_count, 0)
        self.assertTrue(vector_store.initialized)
        parity.assert_not_called()

    def test_conflicting_existing_row_is_refused(self):
        points = migration.validate_export_data(raw_export_points())
        conflicting = points[0]
        different = migration.ExportPoint(
            conflicting.point_id,
            conflicting.document_id,
            conflicting.filename,
            conflicting.page_number,
            conflicting.chunk_id,
            "changed synthetic text",
            conflicting.vector,
        )
        with self.assertRaisesRegex(migration.VectorMigrationError, "conflicts"):
            migration._find_missing_points(points, {conflicting.point_id: different})

        changed_vector = (conflicting.vector[0] + 0.001,) + conflicting.vector[1:]
        different_vector = migration.ExportPoint(
            conflicting.point_id,
            conflicting.document_id,
            conflicting.filename,
            conflicting.page_number,
            conflicting.chunk_id,
            conflicting.text,
            changed_vector,
        )
        with self.assertRaisesRegex(migration.VectorMigrationError, "conflicts"):
            migration._find_missing_points(points, {conflicting.point_id: different_vector})

    def test_conflicting_destination_row_rolls_back_without_insert(self):
        points = migration.validate_export_data(raw_export_points())
        destination = destination_row(points[0])
        destination["text"] = "conflicting synthetic text"
        connection = FakeConnection(destination=[destination])
        engine = FakeEngine(connection)
        with patch.object(migration, "_check_retrieval_parity"):
            with self.assertRaisesRegex(migration.VectorMigrationError, "conflicts"):
                migration.execute_migration(engine, FakeVectorStore(), points)
        self.assertTrue(engine.transaction.rolled_back)
        self.assertEqual(connection.insert_count, 0)

    def test_import_inserts_all_points_and_verifies_inside_one_transaction(self):
        points = migration.validate_export_data(raw_export_points())
        connection = FakeConnection()
        engine = FakeEngine(connection)
        vector_store = FakeVectorStore()
        with patch.object(migration, "_check_retrieval_parity") as parity:
            result = migration.execute_migration(engine, vector_store, points)
        self.assertTrue(engine.transaction.committed)
        self.assertFalse(engine.transaction.rolled_back)
        self.assertTrue(vector_store.initialized)
        self.assertEqual(connection.insert_count, 31)
        self.assertEqual(result.destination_points, 31)
        self.assertEqual(result.missing_points, 31)
        parity.assert_called_once()

    def test_retrieval_parity_uses_discovered_extension_operator_and_threshold(self):
        points = [
            migration.ExportPoint(
                str(uuid.UUID(int=100 + index)), document_id, f"{index}.pdf", 1,
                f"chunk-{index}", "synthetic", tuple(vector),
            )
            for index, (document_id, vector) in enumerate((
                (DOC_A, [1.0] + [0.0] * 383),
                (DOC_B, [-1.0] + [0.0] * 383),
            ))
        ]

        class ParityConnection:
            def __init__(self):
                self.calls = 0

            def execute(self, statement, params):
                self.calls += 1
                sql = str(statement)
                self_test.assertIn('OPERATOR("custom_vectors".<=>)', sql)
                self_test.assertIn("<= :maximum_distance", sql)
                query = tuple(json.loads(params["query_vector"]))
                scoped = params.get("document_id")
                scored = []
                for point in points:
                    if scoped is not None and point.document_id != scoped:
                        continue
                    scored.append((point, migration._cosine_similarity(query, point.vector)))
                scored = [item for item in scored if item[1] >= 0.35]
                scored.sort(key=lambda item: (-item[1], item[0].point_id))
                return FakeResult(rows=[{"point_id": point.point_id, "score": score} for point, score in scored[:12]])

        self_test = self
        connection = ParityConnection()
        migration._check_retrieval_parity(
            connection,
            points,
            vector_type='"custom_vectors".vector(384)',
            cosine_operator='OPERATOR("custom_vectors".<=>)',
            threshold=0.35,
        )
        self.assertEqual(connection.calls, 4)

    def test_insert_failure_rolls_back_the_transaction_without_logging_values(self):
        points = migration.validate_export_data(raw_export_points())
        connection = FakeConnection(fail_on_insert=True)
        engine = FakeEngine(connection)
        with patch.object(migration, "_check_retrieval_parity"):
            with self.assertRaises(RuntimeError) as raised:
                migration.execute_migration(engine, FakeVectorStore(), points)
        self.assertTrue(engine.transaction.rolled_back)
        self.assertNotIn("private fixture value", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
