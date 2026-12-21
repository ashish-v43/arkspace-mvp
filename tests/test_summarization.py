from types import SimpleNamespace
import json
import unittest
from unittest.mock import Mock, patch

from app.services import summarization_service
from app.services.summarization_service import (
    SUMMARY_BATCH_CHAR_LIMIT,
    SummaryProviderError,
    _build_summary_batches,
    _chat,
    _request_notes_with_split_retry,
    _matches_schema,
    _validate_schema,
    _NOTES_RESPONSE_FORMAT,
    _SUMMARY_RESPONSE_FORMAT,
)
from app.services.indexing_service import ExtractedPage, TextChunk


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
            with self.assertRaisesRegex(SummaryProviderError, "matching the required structure"):
                _chat([], 100, _NOTES_RESPONSE_FORMAT)

    def test_provider_error_logs_do_not_include_request_or_provider_text(self):
        error = RuntimeError("confidential source text and credential-value")
        error.status_code = 500
        error.body = {"error": {"code": "server_error", "message": "confidential provider detail"}}
        fake = SimpleNamespace(Groq=lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=Mock(side_effect=error)))
        ))
        import sys

        with patch.object(summarization_service, "GROQ_API_KEY", "credential-value"), \
             patch.dict(sys.modules, {"groq": fake}), \
             self.assertLogs("app.services.summarization_service", level="ERROR") as captured:
            with self.assertRaises(SummaryProviderError):
                _chat([{"role": "user", "content": "confidential source text"}], 100, _NOTES_RESPONSE_FORMAT, stage="notes")

        logs = "\n".join(captured.output)
        self.assertIn("stage=notes", logs)
        self.assertNotIn("confidential source text", logs)
        self.assertNotIn("credential-value", logs)
        self.assertNotIn("confidential provider detail", logs)

    def test_summary_schemas_meet_groq_strict_requirements(self):
        def visit(schema):
            schema_type = schema["type"]
            self.assertIn(schema_type, {"object", "array", "string", "integer"})
            if schema_type == "object":
                self.assertFalse(schema.get("additionalProperties", True))
                self.assertEqual(set(schema["required"]), set(schema["properties"]))
                for child in schema["properties"].values():
                    visit(child)
            elif schema_type == "array":
                visit(schema["items"])
            self.assertNotIn("nullable", schema)
            self.assertNotIn("anyOf", schema)

        for response_format in (_NOTES_RESPONSE_FORMAT, _SUMMARY_RESPONSE_FORMAT):
            self.assertIs(response_format["json_schema"]["strict"], True)
            visit(response_format["json_schema"]["schema"])

    def test_diagnostic_validator_reports_required_failure_categories_without_values(self):
        item_schema = _NOTES_RESPONSE_FORMAT["json_schema"]["schema"]["properties"]["notes"]["items"]
        missing = _validate_schema({"text": "DO_NOT_LOG_TEXT", "pages": [1]}, item_schema)
        self.assertEqual((missing.path, missing.category, missing.expected, missing.actual_category),
                         ("$.kind", "missing_field", "string", "missing"))

        unexpected = _validate_schema({
            "text": "DO_NOT_LOG_TEXT", "pages": [1], "kind": "statement",
            "DO_NOT_LOG_KEY": "DO_NOT_LOG_VALUE",
        }, item_schema)
        self.assertEqual((unexpected.path, unexpected.category, unexpected.expected, unexpected.actual_category),
                         ("$.[unexpected-field]", "unexpected_field", "no additional properties", "present"))

        wrong_type = _validate_schema({"text": "DO_NOT_LOG_TEXT", "pages": "page one", "kind": "statement"}, item_schema)
        self.assertEqual((wrong_type.path, wrong_type.category, wrong_type.expected, wrong_type.actual_category),
                         ("$.pages", "incorrect_type", "array", "string"))

        enum_mismatch = _validate_schema({"text": "DO_NOT_LOG_TEXT", "pages": [1], "kind": "secret-kind-value"}, item_schema)
        self.assertEqual((enum_mismatch.path, enum_mismatch.category, enum_mismatch.expected, enum_mismatch.actual_category),
                         ("$.kind", "enum_mismatch", "one of: statement, interpretation", "string (outside allowed enum)"))
        self.assertNotIn("secret-kind-value", repr(enum_mismatch))

    def test_valid_notes_and_final_summary_pass_diagnostic_validator(self):
        notes = {"notes": [{"text": "Synthetic fact.", "pages": [1], "kind": "statement"}]}
        final = {
            "executive_summary": {"text": "Synthetic summary.", "pages": [1], "kind": "statement"},
            "purpose": {"text": "Synthetic purpose.", "pages": [1], "kind": "statement"},
            "key_points": [], "policies_procedures": [], "responsibilities": [], "requirements": [],
            "interpretation": {"text": "", "pages": [], "kind": "interpretation"},
        }
        self.assertIsNone(_validate_schema(notes, _NOTES_RESPONSE_FORMAT["json_schema"]["schema"]))
        self.assertIsNone(_validate_schema(final, _SUMMARY_RESPONSE_FORMAT["json_schema"]["schema"]))

    def test_fallback_logs_stage_and_schema_path_without_response_content(self):
        response_marker = "PRIVATE_SYNTHETIC_RESPONSE_MARKER"
        invalid = {"notes": [{"text": response_marker, "pages": [1], "kind": "wrong-kind"}]}
        error = RuntimeError("provider rejected constrained output")
        error.status_code = 400
        error.body = {"error": {"code": "json_validate_failed", "message": "invalid schema response"}}
        calls = 0

        def create(**kwargs):
            nonlocal calls
            calls += 1
            if kwargs["response_format"]["type"] == "json_schema":
                raise error
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(invalid)))])

        fake_groq = SimpleNamespace(Groq=lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=create))
        ))
        import sys
        with patch.object(summarization_service, "GROQ_API_KEY", "test-key"), \
             patch.dict(sys.modules, {"groq": SimpleNamespace(Groq=fake_groq.Groq)}), \
             self.assertLogs(summarization_service.logger, level="ERROR") as captured:
            with self.assertRaises(SummaryProviderError):
                _chat([], 100, _NOTES_RESPONSE_FORMAT, stage="final_summary")

        logs = "\n".join(captured.output)
        self.assertIn("stage=final_summary", logs)
        self.assertIn("path=$.notes[0].kind", logs)
        self.assertIn("category=enum_mismatch", logs)
        self.assertIn("actual_category=string (outside allowed enum)", logs)
        self.assertNotIn(response_marker, logs)
        self.assertNotIn("wrong-kind", logs)
        self.assertEqual(calls, 2)

    def test_notes_fallback_diagnostic_identifies_notes_stage(self):
        error = RuntimeError("provider rejected constrained output")
        error.status_code = 400
        error.body = {"error": {"code": "json_validate_failed", "message": "invalid response"}}
        calls = 0

        def create(**kwargs):
            nonlocal calls
            calls += 1
            if kwargs["response_format"]["type"] == "json_schema":
                raise error
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='{"notes":[42]}'))])

        fake_groq = SimpleNamespace(Groq=lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=create))
        ))
        import sys
        with patch.object(summarization_service, "GROQ_API_KEY", "test-key"), \
             patch.dict(sys.modules, {"groq": SimpleNamespace(Groq=fake_groq.Groq)}), \
             self.assertLogs(summarization_service.logger, level="ERROR") as captured:
            with self.assertRaises(SummaryProviderError):
                _chat([], 100, _NOTES_RESPONSE_FORMAT, stage="notes")

        logs = "\n".join(captured.output)
        self.assertIn("stage=notes", logs)
        self.assertIn("path=$.notes[0]", logs)
        self.assertIn("category=incorrect_type", logs)
        self.assertEqual(calls, 2)

    def test_fallback_uses_json_mode_and_accepts_only_schema_valid_notes(self):
        notes = {"notes": [{"text": "Retention is 47 days.", "pages": [1], "kind": "statement"}]}
        calls = []

        def create(**kwargs):
            calls.append(kwargs["response_format"])
            if kwargs["response_format"]["type"] == "json_schema":
                error = RuntimeError("provider rejected constrained generation")
                error.status_code = 400
                error.body = {"error": {"code": "json_validate_failed", "message": "invalid"}}
                raise error
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(notes)))])

        fake_groq = SimpleNamespace(Groq=lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=create))
        ))
        import sys
        with patch.object(summarization_service, "GROQ_API_KEY", "test-key"), patch.dict(
            sys.modules, {"groq": SimpleNamespace(Groq=fake_groq.Groq)}
        ):
            result = _chat([], 100, _NOTES_RESPONSE_FORMAT)

        self.assertEqual(json.loads(result), notes)
        self.assertEqual(calls, [_NOTES_RESPONSE_FORMAT, {"type": "json_object"}])
        self.assertTrue(_matches_schema(notes, _NOTES_RESPONSE_FORMAT["json_schema"]["schema"]))

    def test_generate_summary_mocks_notes_and_final_groq_responses(self):
        note_response = {"notes": [{"text": "Retention is 47 days.", "pages": [1], "kind": "statement"}]}
        final_response = {
            "executive_summary": {"text": "The archive keeps records for 47 days.", "pages": [1], "kind": "statement"},
            "purpose": {"text": "Records are retained for review.", "pages": [1], "kind": "statement"},
            "key_points": [], "policies_procedures": [], "responsibilities": [], "requirements": [],
            "interpretation": {"text": "", "pages": [], "kind": "statement"},
        }
        responses = [note_response, final_response]
        formats = []

        def create(**kwargs):
            formats.append(kwargs["response_format"])
            value = responses.pop(0)
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(value)))])

        fake_groq = SimpleNamespace(Groq=lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=create))
        ))
        db = Mock()
        db.query.return_value.filter_by.return_value.first.return_value = None
        document = SimpleNamespace(
            id="test-doc", stored_filename="test-doc.pdf", filename="test.pdf",
            processing_status="indexed", content_hash="old-hash",
        )
        chunk = TextChunk("test-doc", "test.pdf", 1, "page-1-chunk-1", "Retention is 47 days.")
        with patch.object(summarization_service, "GROQ_API_KEY", "test-key"), \
             patch.object(summarization_service, "get_file_storage", return_value=Mock(read=Mock(return_value=b"pdf-bytes"))), \
             patch.object(summarization_service, "extract_pdf_pages", return_value=[ExtractedPage(1, "Retention is 47 days.")]), \
             patch.object(summarization_service, "build_chunks", return_value=[chunk]), \
             patch.dict(__import__("sys").modules, {"groq": SimpleNamespace(Groq=fake_groq.Groq)}):
            row = summarization_service.generate_summary(db, document)

        self.assertEqual(formats, [_NOTES_RESPONSE_FORMAT, _SUMMARY_RESPONSE_FORMAT])
        self.assertIn("47 days", row.content)
        db.commit.assert_called_once_with()

    def test_failed_generation_does_not_commit_cache_or_change_document_hash(self):
        db = Mock()
        db.query.return_value.filter_by.return_value.first.return_value = None
        document = SimpleNamespace(
            id="test-doc", stored_filename="test-doc.pdf", filename="test.pdf",
            processing_status="indexed", content_hash="original-hash",
        )
        chunk = TextChunk("test-doc", "test.pdf", 1, "page-1-chunk-1", "Retention is 47 days.")
        with patch.object(summarization_service, "get_file_storage", return_value=Mock(read=Mock(return_value=b"pdf-bytes"))), \
             patch.object(summarization_service, "extract_pdf_pages", return_value=[ExtractedPage(1, "Retention is 47 days.")]), \
             patch.object(summarization_service, "build_chunks", return_value=[chunk]), \
             patch.object(summarization_service, "_chat", side_effect=SummaryProviderError("provider unavailable")):
            with self.assertRaisesRegex(SummaryProviderError, "provider unavailable"):
                summarization_service.generate_summary(db, document)

        self.assertEqual(document.content_hash, "original-hash")
        db.commit.assert_not_called()
        db.add.assert_not_called()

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

    def test_unsplittable_structured_output_failure_is_not_retried_or_dropped(self):
        chunks = [SimpleNamespace(page_number=1, text="complete source chunk")]
        request = Mock(side_effect=SummaryProviderError(
            "structured output rejected", provider_code="json_validate_failed"
        ))

        with self.assertRaisesRegex(SummaryProviderError, "structured output rejected"):
            _request_notes_with_split_retry(chunks, request)

        request.assert_called_once_with(chunks)


if __name__ == "__main__":
    unittest.main()
