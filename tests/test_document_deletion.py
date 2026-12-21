from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.database.database import Base
from app.database.models import Document
from app.services import document_service
from app.services.file_storage import LocalFileStorage


class DocumentDeletionTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.engine = create_engine(f"sqlite:///{Path(self.temp.name) / 'test.db'}")
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine)
        self.db = self.Session()
        self.document = Document(
            id="test-document-1", filename="policy.pdf", stored_filename="test-document-1.pdf",
            processing_status="indexed", extracted_text_length=10,
        )
        self.db.add(self.document)
        self.db.commit()
        self.qdrant_delete = patch("app.services.indexing_service.delete_document_vectors")
        self.delete_vectors = self.qdrant_delete.start()
        self.addCleanup(self.qdrant_delete.stop)
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(self.engine.dispose)
        self.addCleanup(self.db.close)

    def _persisted_document(self):
        self.db.expire_all()
        return self.db.get(Document, "test-document-1")

    def test_supabase_storage_failure_keeps_document_and_vectors_for_retry(self):
        storage = Mock()
        storage.delete.side_effect = [RuntimeError("storage unavailable"), None]
        with patch.object(document_service, "get_file_storage", return_value=storage):
            with self.assertRaisesRegex(RuntimeError, "storage unavailable"):
                document_service.delete_document(self.db, self.document)

            pending = self._persisted_document()
            self.assertEqual(pending.processing_status, "deleting")
            self.delete_vectors.assert_not_called()

            document_service.delete_document(self.db, pending)

        self.assertIsNone(self._persisted_document())
        self.delete_vectors.assert_called_once_with("test-document-1", self.db)
        self.assertEqual(storage.delete.call_count, 2)

    def test_qdrant_failure_keeps_retryable_row_after_file_removal(self):
        storage = Mock()
        self.delete_vectors.side_effect = [RuntimeError("qdrant unavailable"), None]
        with patch.object(document_service, "get_file_storage", return_value=storage):
            with self.assertRaisesRegex(RuntimeError, "qdrant unavailable"):
                document_service.delete_document(self.db, self.document)

            pending = self._persisted_document()
            self.assertEqual(pending.processing_status, "deleting")
            document_service.delete_document(self.db, pending)

        self.assertIsNone(self._persisted_document())
        self.assertEqual(storage.delete.call_count, 2)
        self.assertEqual(self.delete_vectors.call_count, 2)

    def test_database_final_delete_failure_is_durable_and_retryable(self):
        with TemporaryDirectory() as directory, patch(
            "app.services.file_storage.UPLOAD_DIR", Path(directory)
        ):
            storage = LocalFileStorage()
            storage.save(self.document.stored_filename, b"%PDF-test")
            with patch.object(document_service, "get_file_storage", return_value=storage):
                commits = 0

                def fail_second_commit(session):
                    nonlocal commits
                    commits += 1
                    if commits == 2:
                        raise RuntimeError("database unavailable")

                event.listen(self.db, "before_commit", fail_second_commit)
                try:
                    with self.assertRaisesRegex(RuntimeError, "database unavailable"):
                        document_service.delete_document(self.db, self.document)
                finally:
                    event.remove(self.db, "before_commit", fail_second_commit)
                    self.db.rollback()

                self.assertFalse((Path(directory) / self.document.stored_filename).exists())
                pending = self._persisted_document()
                self.assertEqual(pending.processing_status, "deleting")
                document_service.delete_document(self.db, pending)

        self.assertIsNone(self._persisted_document())
        self.delete_vectors.assert_called_with("test-document-1", self.db)

    def test_success_removes_file_vectors_and_database_record(self):
        with TemporaryDirectory() as directory, patch(
            "app.services.file_storage.UPLOAD_DIR", Path(directory)
        ):
            storage = LocalFileStorage()
            storage.save(self.document.stored_filename, b"%PDF-test")
            with patch.object(document_service, "get_file_storage", return_value=storage):
                document_service.delete_document(self.db, self.document)

            self.assertFalse((Path(directory) / self.document.stored_filename).exists())
        self.assertIsNone(self._persisted_document())
        self.delete_vectors.assert_called_once_with("test-document-1", self.db)


if __name__ == "__main__":
    unittest.main()
