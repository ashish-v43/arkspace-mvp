from types import SimpleNamespace
import sys
import unittest
from unittest.mock import Mock, patch

from app.config import GROQ_MODEL as CONFIGURED_GROQ_MODEL
from app.services import assistant_service, summarization_service
from app.services.assistant_service import (
    ASSISTANT_MAX_COMPLETION_TOKENS,
    GroqProviderError,
    RetrievedEvidence,
    generate_grounded_answer,
)


class AssistantGroqResponseTests(unittest.TestCase):
    def setUp(self):
        self.evidence = [RetrievedEvidence(
            document_id="doc-test",
            filename="policy.pdf",
            page_number=2,
            chunk_id="page-2-chunk-1",
            text="Accounts are created by the system administrator.",
            score=0.87,
        )]

    @staticmethod
    def fake_groq(completion):
        client = SimpleNamespace(chat=SimpleNamespace(
            completions=SimpleNamespace(create=Mock(return_value=completion)),
        ))

        class FakeGroq:
            def __init__(self, *, api_key):
                self.chat = client.chat

        return FakeGroq, client

    def test_empty_response_raises_provider_error_and_logs_only_safe_metadata(self):
        completion = SimpleNamespace(
            choices=[SimpleNamespace(
                finish_reason="length",
                message=SimpleNamespace(content=None, refusal="Sensitive refusal details"),
            )],
            usage=SimpleNamespace(prompt_tokens=1200, completion_tokens=400, total_tokens=1600),
        )
        fake_groq, _ = self.fake_groq(completion)

        with patch("app.services.assistant_service.GROQ_API_KEY", "test-key"), \
             patch.dict(sys.modules, {"groq": SimpleNamespace(Groq=fake_groq)}), \
             self.assertLogs("app.services.assistant_service", level="INFO") as captured:
            with self.assertRaisesRegex(GroqProviderError, "empty answer"):
                generate_grounded_answer("How are accounts managed?", self.evidence)

        logs = "\n".join(captured.output)
        self.assertIn("choices_count=1", logs)
        self.assertIn("finish_reason=length", logs)
        self.assertIn("message_content_present=False", logs)
        self.assertIn("refusal_present=True", logs)
        self.assertIn("completion_tokens=400", logs)
        self.assertNotIn("Sensitive refusal details", logs)
        self.assertNotIn("test-key", logs)
        self.assertNotIn(self.evidence[0].text, logs)

    def test_normal_response_returns_answer_and_uses_gpt_oss_completion_settings(self):
        completion = SimpleNamespace(
            choices=[SimpleNamespace(
                finish_reason="stop",
                message=SimpleNamespace(content="Accounts are created by an administrator.", refusal=None),
            )],
            usage=SimpleNamespace(prompt_tokens=1200, completion_tokens=80, total_tokens=1280),
        )
        fake_groq, client = self.fake_groq(completion)

        with patch("app.services.assistant_service.GROQ_API_KEY", "test-key"), \
             patch.dict(sys.modules, {"groq": SimpleNamespace(Groq=fake_groq)}):
            answer = generate_grounded_answer("How are accounts managed?", self.evidence)

        self.assertEqual(answer, "Accounts are created by an administrator.")
        request = client.chat.completions.create.call_args.kwargs
        self.assertEqual(request["max_completion_tokens"], ASSISTANT_MAX_COMPLETION_TOKENS)
        self.assertFalse(request["include_reasoning"])

    def test_assistant_and_summarization_use_same_model_and_supported_reasoning_option(self):
        responses = [
            SimpleNamespace(choices=[SimpleNamespace(
                finish_reason="stop",
                message=SimpleNamespace(content="Grounded assistant answer.", refusal=None),
            )]),
            SimpleNamespace(choices=[SimpleNamespace(
                finish_reason="stop",
                message=SimpleNamespace(content='{"notes": []}', refusal=None),
            )]),
        ]
        client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(
            create=Mock(side_effect=responses),
        )))

        class FakeGroq:
            def __init__(self, *, api_key):
                self.chat = client.chat

        with patch("app.services.assistant_service.GROQ_API_KEY", "test-key"), \
             patch("app.services.summarization_service.GROQ_API_KEY", "test-key"), \
             patch.dict(sys.modules, {"groq": SimpleNamespace(Groq=FakeGroq)}):
            assistant_service.generate_grounded_answer("A supported question", self.evidence)
            summarization_service._chat(
                [{"role": "user", "content": "Safe fixture source text."}],
                64,
                {"type": "json_schema", "json_schema": {"name": "fixture", "schema": {}}},
            )

        assistant_request, summary_request = [call.kwargs for call in client.chat.completions.create.call_args_list]
        self.assertEqual(assistant_request["model"], CONFIGURED_GROQ_MODEL)
        self.assertEqual(summary_request["model"], CONFIGURED_GROQ_MODEL)
        self.assertFalse(assistant_request["include_reasoning"])
        self.assertFalse(summary_request["include_reasoning"])
        self.assertNotIn("extra_body", summary_request)


if __name__ == "__main__":
    unittest.main()
