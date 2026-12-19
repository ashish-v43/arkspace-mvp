import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from qdrant_client import QdrantClient
from qdrant_client.models import Distance, VectorParams

from app.services import indexing_service


class QdrantClientConfigurationTests(unittest.TestCase):
    def setUp(self):
        indexing_service._QDRANT_CLIENT = None
        self.client = Mock()
        self.client_factory = patch.object(indexing_service, "QdrantClient", return_value=self.client)
        self.create_client = self.client_factory.start()
        self.addCleanup(self.client_factory.stop)
        self.addCleanup(setattr, indexing_service, "_QDRANT_CLIENT", None)

    def test_embedded_mode_uses_configured_local_path(self):
        with tempfile.TemporaryDirectory() as directory:
            storage_path = Path(directory) / "qdrant"
            with patch.multiple(
                indexing_service,
                QDRANT_MODE="embedded",
                QDRANT_PATH=storage_path,
                QDRANT_URL="",
            ):
                client = indexing_service.get_qdrant_client()

        self.assertIs(client, self.client)
        self.create_client.assert_called_once_with(path=str(storage_path))

    def test_embedded_mode_creates_collection_in_temporary_storage(self):
        indexing_service._QDRANT_CLIENT = None
        with tempfile.TemporaryDirectory() as directory:
            storage_path = Path(directory) / "qdrant"
            with patch.multiple(
                indexing_service,
                QDRANT_MODE="embedded",
                QDRANT_PATH=storage_path,
                QDRANT_URL="",
                QdrantClient=QdrantClient,
            ):
                client = indexing_service.get_qdrant_client()
                client.create_collection(
                    collection_name="temporary_compatibility_check",
                    vectors_config=VectorParams(size=2, distance=Distance.COSINE),
                )
                self.assertTrue(client.collection_exists("temporary_compatibility_check"))
                indexing_service.close_qdrant_client()

    def test_server_mode_uses_configured_url(self):
        with patch.multiple(
            indexing_service,
            QDRANT_MODE="server",
            QDRANT_URL="http://qdrant:6333",
            QDRANT_API_KEY=None,
        ):
            client = indexing_service.get_qdrant_client()
            second_client = indexing_service.get_qdrant_client()

        self.assertIs(client, self.client)
        self.assertIs(second_client, self.client)
        self.create_client.assert_called_once_with(url="http://qdrant:6333")

    def test_server_mode_passes_configured_api_key(self):
        with patch.multiple(
            indexing_service,
            QDRANT_MODE="server",
            QDRANT_URL="https://cluster.example",
            QDRANT_API_KEY="test-qdrant-key",
        ):
            client = indexing_service.get_qdrant_client()

        self.assertIs(client, self.client)
        self.create_client.assert_called_once_with(
            url="https://cluster.example", api_key="test-qdrant-key"
        )

    def test_server_mode_requires_url(self):
        with patch.multiple(indexing_service, QDRANT_MODE="server", QDRANT_URL=""):
            with self.assertRaisesRegex(RuntimeError, "QDRANT_URL must be set"):
                indexing_service.get_qdrant_client()

        self.create_client.assert_not_called()

    def test_close_closes_cached_client_and_clears_singleton(self):
        with patch.multiple(
            indexing_service,
            QDRANT_MODE="server",
            QDRANT_URL="http://qdrant:6333",
        ):
            indexing_service.get_qdrant_client()
            indexing_service.close_qdrant_client()

        self.client.close.assert_called_once_with()
        self.assertIsNone(indexing_service._QDRANT_CLIENT)


if __name__ == "__main__":
    unittest.main()
