from __future__ import annotations

import hashlib
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from app.database.models import Document
from app.migrate_pdfs_to_supabase import DocumentObject, migrate_pdf_objects, read_document_records


def document_record(document_id: str, contents: bytes) -> DocumentObject:
    return DocumentObject(document_id, f"{document_id}.pdf", hashlib.sha256(contents).hexdigest())


class FakeStorage:
    def __init__(self, objects=None):
        self.objects = dict(objects or {})
        self.read_if_exists_calls = []
        self.read_calls = []
        self.save_calls = []

    def read_if_exists(self, stored_filename):
        self.read_if_exists_calls.append(stored_filename)
        return self.objects.get(stored_filename)

    def read(self, stored_filename):
        self.read_calls.append(stored_filename)
        return self.objects[stored_filename]

    def save(self, stored_filename, contents):
        self.save_calls.append((stored_filename, contents))
        if stored_filename in self.objects:
            raise RuntimeError("object already exists")
        self.objects[stored_filename] = contents


class FakeSession:
    def __init__(self, rows):
        self.rows = rows
        self.statement = None

    def execute(self, statement):
        self.statement = statement
        return SimpleNamespace(all=lambda: self.rows)


class PdfStorageMigrationTests(unittest.TestCase):
    def test_database_reader_selects_only_document_id_filename_and_hash(self):
        session = FakeSession([SimpleNamespace(id="doc-1", stored_filename="doc-1.pdf", content_hash="a" * 64)])
        result = read_document_records(session, Document)
        self.assertEqual(result, [DocumentObject("doc-1", "doc-1.pdf", "a" * 64)])
        self.assertEqual(
            set(session.statement.selected_columns.keys()),
            {"id", "stored_filename", "content_hash"},
        )

    def test_hash_mismatch_refuses_all_storage_operations(self):
        with TemporaryDirectory() as directory:
            contents = b"%PDF-source"
            (Path(directory) / "doc-1.pdf").write_bytes(contents)
            record = DocumentObject("doc-1", "doc-1.pdf", "0" * 64)
            storage = FakeStorage()
            results = migrate_pdf_objects([record], Path(directory), storage, expected_count=1)

        self.assertEqual(results[0].source_validation, "failed")
        self.assertFalse(results[0].success)
        self.assertEqual(storage.read_if_exists_calls, [])
        self.assertEqual(storage.save_calls, [])

    def test_missing_source_pdf_refuses_upload(self):
        with TemporaryDirectory() as directory:
            storage = FakeStorage()
            results = migrate_pdf_objects(
                [DocumentObject("doc-1", "doc-1.pdf", "a" * 64)],
                Path(directory),
                storage,
                expected_count=1,
            )

        self.assertEqual(results[0].source_validation, "failed")
        self.assertFalse(results[0].success)
        self.assertEqual(storage.read_if_exists_calls, [])
        self.assertEqual(storage.save_calls, [])

    def test_existing_matching_object_is_verified_without_overwrite(self):
        with TemporaryDirectory() as directory:
            contents = b"%PDF-matching"
            (Path(directory) / "doc-1.pdf").write_bytes(contents)
            storage = FakeStorage({"doc-1.pdf": contents})
            results = migrate_pdf_objects(
                [document_record("doc-1", contents)], Path(directory), storage, expected_count=1
            )

        self.assertTrue(results[0].success)
        self.assertEqual(results[0].object_status, "already_present")
        self.assertEqual(results[0].downloaded_verification, "passed")
        self.assertEqual(storage.save_calls, [])

    def test_existing_mismatching_object_is_never_overwritten(self):
        with TemporaryDirectory() as directory:
            source = b"%PDF-correct-source"
            (Path(directory) / "doc-1.pdf").write_bytes(source)
            storage = FakeStorage({"doc-1.pdf": b"%PDF-different-existing-object"})
            results = migrate_pdf_objects(
                [document_record("doc-1", source)], Path(directory), storage, expected_count=1
            )

        self.assertFalse(results[0].success)
        self.assertEqual(results[0].object_status, "existing_mismatch")
        self.assertEqual(results[0].downloaded_verification, "failed")
        self.assertEqual(storage.save_calls, [])

    def test_existing_mismatch_prevents_uploading_another_missing_object(self):
        with TemporaryDirectory() as directory:
            first = b"%PDF-first-correct"
            second = b"%PDF-second-correct"
            (Path(directory) / "doc-1.pdf").write_bytes(first)
            (Path(directory) / "doc-2.pdf").write_bytes(second)
            storage = FakeStorage({"doc-1.pdf": b"%PDF-first-different"})
            results = migrate_pdf_objects(
                [document_record("doc-1", first), document_record("doc-2", second)],
                Path(directory),
                storage,
            )

        self.assertEqual(results[0].object_status, "existing_mismatch")
        self.assertEqual(results[1].object_status, "not_uploaded_conflict")
        self.assertEqual(storage.save_calls, [])

    def test_missing_object_uploads_then_downloads_and_verifies(self):
        with TemporaryDirectory() as directory:
            contents = b"%PDF-to-upload"
            (Path(directory) / "doc-1.pdf").write_bytes(contents)
            storage = FakeStorage()
            results = migrate_pdf_objects(
                [document_record("doc-1", contents)], Path(directory), storage, expected_count=1
            )

        self.assertTrue(results[0].success)
        self.assertEqual(results[0].object_status, "uploaded")
        self.assertEqual(results[0].downloaded_verification, "passed")
        self.assertEqual(storage.save_calls, [("doc-1.pdf", contents)])
        self.assertEqual(storage.read_calls, ["doc-1.pdf"])

    def test_one_invalid_source_prevents_uploading_another_valid_source(self):
        with TemporaryDirectory() as directory:
            contents = b"%PDF-valid"
            (Path(directory) / "doc-1.pdf").write_bytes(contents)
            storage = FakeStorage()
            results = migrate_pdf_objects(
                [document_record("doc-1", contents), DocumentObject("doc-2", "doc-2.pdf", "b" * 64)],
                Path(directory),
                storage,
            )

        self.assertEqual(len(results), 2)
        self.assertFalse(any(result.success for result in results))
        self.assertEqual(storage.read_if_exists_calls, [])
        self.assertEqual(storage.save_calls, [])


if __name__ == "__main__":
    unittest.main()
