from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from io import BytesIO
from unittest.mock import patch

from app.services.file_storage import SupabaseFileStorage, get_file_storage


class SupabaseFileStorageTests(unittest.TestCase):
    def setUp(self):
        self.storage = SupabaseFileStorage(
            "https://project.supabase.co", "server-secret", "arkspace-documents"
        )

    def test_upload_uses_private_object_endpoint_and_backend_auth_headers(self):
        response = BytesIO(b"{}")
        with patch("app.services.file_storage.urlopen", return_value=response) as request:
            self.storage.save("document-id.pdf", b"%PDF-test")

        sent = request.call_args.args[0]
        self.assertEqual(sent.method, "POST")
        self.assertEqual(sent.full_url, "https://project.supabase.co/storage/v1/object/arkspace-documents/document-id.pdf")
        self.assertEqual(sent.data, b"%PDF-test")
        self.assertEqual(sent.get_header("Apikey"), "server-secret")
        self.assertEqual(sent.get_header("Authorization"), "Bearer server-secret")

    def test_download_returns_pdf_bytes(self):
        with patch("app.services.file_storage.urlopen", return_value=BytesIO(b"%PDF-test")) as request:
            contents = self.storage.read("document-id.pdf")

        self.assertEqual(contents, b"%PDF-test")
        self.assertEqual(request.call_args.args[0].method, "GET")

    def test_read_if_exists_returns_none_for_supabase_object_not_found(self):
        from urllib.error import HTTPError

        missing = HTTPError(
            "https://project.supabase.co/storage/v1/object/arkspace-documents/document-id.pdf",
            400,
            "Bad Request",
            {},
            BytesIO(b'{"message":"Object not found"}'),
        )
        with patch("app.services.file_storage.urlopen", side_effect=missing):
            self.assertIsNone(self.storage.read_if_exists("document-id.pdf"))

    def test_delete_uses_bucket_object_delete_api(self):
        with patch("app.services.file_storage.urlopen", return_value=BytesIO(b"{}")) as request:
            self.storage.delete("document-id.pdf")

        sent = request.call_args.args[0]
        self.assertEqual(sent.method, "DELETE")
        self.assertEqual(sent.full_url, "https://project.supabase.co/storage/v1/object/arkspace-documents")
        self.assertEqual(sent.data, b'{"prefixes":["document-id.pdf"]}')

    def test_secret_is_not_in_storage_error(self):
        from urllib.error import URLError

        with patch("app.services.file_storage.urlopen", side_effect=URLError("request failed")):
            with self.assertRaisesRegex(RuntimeError, "operation failed") as raised:
                self.storage.read("document-id.pdf")
        self.assertNotIn("server-secret", str(raised.exception))

    def test_storage_mode_selects_local_by_default_configuration(self):
        with patch("app.services.file_storage.STORAGE_MODE", "local"):
            from app.services.file_storage import LocalFileStorage
            self.assertIsInstance(get_file_storage(), LocalFileStorage)


class LocalFileStorageTests(unittest.TestCase):
    def test_save_read_delete_and_missing_file(self):
        from app.services.file_storage import LocalFileStorage

        with TemporaryDirectory() as directory, patch(
            "app.services.file_storage.UPLOAD_DIR", Path(directory)
        ):
            storage = LocalFileStorage()
            contents = b"%PDF-disposable-local-test"
            storage.save("temporary.pdf", contents)
            path = Path(directory) / "temporary.pdf"
            self.assertEqual(storage.read("temporary.pdf"), contents)
            storage.delete("temporary.pdf")
            self.assertFalse(path.exists())
            with self.assertRaises(FileNotFoundError):
                storage.read("temporary.pdf")
            storage.delete("temporary.pdf")  # Local delete is idempotent.


if __name__ == "__main__":
    unittest.main()
