from __future__ import annotations

import asyncio
from tempfile import TemporaryDirectory
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi import Request

from app import config, main
from app.routes import compliance
from app.services import indexing_service
from app.services import summarization_service


class CloudReadinessTests(unittest.TestCase):
    def test_read_only_mode_blocks_all_known_mutation_methods(self):
        for method, path in [
            ("POST", "/api/documents/upload"),
            ("PATCH", "/api/documents/document-id"),
            ("DELETE", "/api/documents/document-id"),
            ("POST", "/api/documents/document-id/index"),
            ("POST", "/api/documents/document-id/summary"),
            ("PUT", "/api/compliance/controls/A.5.1/assessment"),
            ("POST", "/api/findings"),
            ("DELETE", "/api/findings/ARK-FND-1"),
            ("POST", "/api/controls/A.5.1/evidence"),
        ]:
            with self.subTest(method=method, path=path):
                self.assertTrue(main.is_blocked_read_only_request(method, path))

    def test_read_only_mode_allows_read_only_generation_operations(self):
        allowed = [
            ("GET", "/api/documents"),
            ("POST", "/api/assistant/ask"),
            ("POST", "/api/compliance/gaps/A.5.1/analysis"),
            ("POST", "/api/reports/pdf"),
        ]
        for method, path in allowed:
            with self.subTest(method=method, path=path):
                self.assertFalse(main.is_blocked_read_only_request(method, path))

    def test_cloud_read_only_configuration_requires_cloud_backends_and_no_startup_writes(self):
        values = {
            "DATABASE_URL": "postgresql+psycopg://operator@pooler.example/db",
            "READ_ONLY_MODE": True,
            "AUTO_INIT_DATABASE": False,
            "AUTO_SEED_CONTROLS": False,
            "STORAGE_MODE": "supabase",
            "VECTOR_STORE": "pgvector",
            "QDRANT_MODE": "embedded",
            "QDRANT_URL": "",
            "SUPABASE_URL": "https://project.example",
            "SUPABASE_SECRET_KEY": "secret-is-test-only",
            "SUPABASE_STORAGE_BUCKET": "arkspace-documents",
            "GROQ_API_KEY": "groq-secret-test-only",
        }
        with patch.multiple(config, **values):
            config.validate_runtime_configuration()

        with patch.multiple(config, **{**values, "AUTO_INIT_DATABASE": True}):
            with self.assertRaisesRegex(RuntimeError, "cannot be combined"):
                config.validate_runtime_configuration()

    def test_pgvector_configuration_rejects_sqlite_without_connecting(self):
        values = {
            "DATABASE_URL": "sqlite:///never-opened.db",
            "READ_ONLY_MODE": False,
            "STORAGE_MODE": "local",
            "VECTOR_STORE": "pgvector",
            "QDRANT_MODE": "embedded",
            "QDRANT_URL": "",
            "SUPABASE_URL": "",
            "SUPABASE_SECRET_KEY": None,
            "SUPABASE_STORAGE_BUCKET": "arkspace-documents",
        }
        with patch.multiple(config, **values):
            with self.assertRaisesRegex(RuntimeError, "requires a PostgreSQL"):
                config.validate_runtime_configuration()

    def test_postgres_read_only_startup_skips_schema_creation_and_control_seeding(self):
        vector_store = Mock()

        async def exercise_lifespan():
            async with main.lifespan(main.app):
                pass

        with patch.object(main, "validate_runtime_configuration"), \
             patch.object(main, "DATABASE_URL", "postgresql+psycopg://operator@pooler.example/db"), \
             patch.object(main, "AUTO_INIT_DATABASE", False), \
             patch.object(main, "AUTO_SEED_CONTROLS", False), \
             patch.object(main, "READ_ONLY_MODE", True), \
             patch.object(main, "STORAGE_MODE", "supabase"), \
             patch.object(main, "VECTOR_STORE", "pgvector"), \
             patch.object(main, "get_vector_store", return_value=vector_store), \
             patch.object(main, "create_tables") as create_tables, \
             patch.object(main, "SessionLocal") as sessions, \
             patch.object(main.database_engine, "dispose") as dispose:
            asyncio.run(exercise_lifespan())

        create_tables.assert_not_called()
        sessions.assert_not_called()
        vector_store.initialize.assert_called_once_with()
        dispose.assert_called_once_with()

    def test_read_only_middleware_returns_forbidden_before_mutation_route(self):
        scope = {
            "type": "http", "method": "DELETE", "path": "/api/documents/real-document",
            "raw_path": b"/api/documents/real-document", "query_string": b"", "headers": [],
            "server": ("testserver", 80), "scheme": "http", "client": ("127.0.0.1", 1234),
        }
        request = Request(scope)

        async def call_next(_request):
            self.fail("The mutation handler must not be called in read-only mode.")

        async def exercise():
            with patch.object(main, "READ_ONLY_MODE", True):
                return await main.enforce_read_only_mode(request, call_next)

        response = asyncio.run(exercise())
        self.assertEqual(response.status_code, 403)

    def test_read_only_compliance_get_does_not_seed_controls(self):
        db = Mock()
        db.query.return_value.options.return_value.all.return_value = []
        with patch.object(compliance, "AUTO_SEED_CONTROLS", True), \
             patch.object(compliance, "READ_ONLY_MODE", True), \
             patch.object(compliance, "seed_controls") as seed:
            self.assertEqual(compliance.list_controls(db), [])
        seed.assert_not_called()

    def test_read_only_summary_cache_check_does_not_delete_stale_record(self):
        db = Mock()
        row = Mock(content_hash="old-hash")
        db.query.return_value.filter_by.return_value.first.return_value = row
        document = Mock(id="document-id", stored_filename="document-id.pdf", content_hash="new-hash")
        with patch.object(summarization_service, "get_file_storage", return_value=Mock(read=Mock(return_value=b"new-file"))):
            result = summarization_service.get_current_summary(db, document, purge_stale=False)

        self.assertIsNone(result)
        db.delete.assert_not_called()
        db.commit.assert_not_called()

    def test_container_uses_render_port_and_local_fallback(self):
        dockerfile = (Path(__file__).resolve().parents[1] / "backend" / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("--host 0.0.0.0", dockerfile)
        self.assertIn("--port ${PORT:-8000}", dockerfile)
        self.assertIn("--no-access-log", dockerfile)

    def test_fastembed_uses_configured_cache_path_without_downloading_a_model(self):
        with TemporaryDirectory() as directory:
            constructor = Mock(return_value=object())
            indexing_service.get_embedding_model.cache_clear()
            try:
                with patch.object(indexing_service, "FASTEMBED_CACHE_PATH", Path(directory) / "model-cache"), \
                     patch.object(indexing_service, "EMBEDDING_MODEL", "test-model"), \
                     patch.dict(__import__("sys").modules, {"fastembed": SimpleNamespace(TextEmbedding=constructor)}):
                    indexing_service.get_embedding_model()
            finally:
                indexing_service.get_embedding_model.cache_clear()

        constructor.assert_called_once_with(model_name="test-model", cache_dir=str(Path(directory) / "model-cache"))


if __name__ == "__main__":
    unittest.main()
