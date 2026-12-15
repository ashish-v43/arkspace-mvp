from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from app.services import summarization_service
from app.services.summarization_service import (
    SUMMARY_BATCH_CHAR_LIMIT,
    SummaryProviderError,
    _build_summary_batches,
    _chat,
    _request_notes_with_split_retry,
)


class SummaryBatchingTests(unittest.TestCase):
    def test_batches_keep_all_chunks_and_bound_request_source_size(self):
        chunks = [
            SimpleNamespace(text="a" * size, page_number=index)
            for index, size in enumerate((2700, 2600, 2800, 2500, 1900), start=1)
        ]

        batches = _build_summary_batches(chunks)

        self.assertEqual([chunk for batch in batches for chunk in batch], chunks)
        self.assertEqual(len(batches), 3)
        self.assertTrue(all(sum(len(chunk.text) for chunk in batch) <= SUMMARY_BATCH_CHAR_LIMIT for batch in batches))

    def test_json_validation_error_is_not_reported_as_model_unavailable(self):
        error = RuntimeError("provider rejected structured output")
        error.status_code = 400
        error.body = {"error": {"code": "json_validate_failed", "message": "invalid structured response"}}
        fake_groq = SimpleNamespace(
            Groq=lambda **kwargs: SimpleNamespace(
                chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kwargs: (_ for _ in ()).throw(error)))
            )
        )

        import sys
        with patch.object(summarization_service, "GROQ_API_KEY", "test-key"), \
             patch.dict(sys.modules, {"groq": SimpleNamespace(Groq=fake_groq.Groq)}):
            with self.assertRaisesRegex(SummaryProviderError, "valid structured summary notes"):
                _chat([], 100, {})

    def test_rejected_notes_request_retries_complete_chunks_in_order(self):
        chunks = [SimpleNamespace(page_number=page, text=f"source-{page}") for page in range(1, 5)]

        def request(section):
            if len(section) > 2:
                raise SummaryProviderError("retry", provider_code="json_validate_failed")
            return [{"text": f"note-{item.page_number}", "pages": [item.page_number]} for item in section]

        notes = _request_notes_with_split_retry(chunks, request)

        self.assertEqual([note["pages"][0] for note in notes], [1, 2, 3, 4])

    def test_non_splittable_provider_limit_does_not_repeat_request(self):
        chunks = [SimpleNamespace(page_number=page, text="source") for page in range(1, 5)]
        request = Mock(side_effect=SummaryProviderError("daily token limit"))

        with self.assertRaisesRegex(SummaryProviderError, "daily token limit"):
            _request_notes_with_split_retry(chunks, request)

        request.assert_called_once_with(chunks)


if __name__ == "__main__":
    unittest.main()
