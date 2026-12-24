import json
import os
import unittest
from unittest.mock import patch

from app.ai.provider_manager import (
    AIProviderError,
    _call_with_generation_retries,
    _is_retryable_generation_error,
    _safe_generation_summary,
    generate_intake_result,
)


VALID_RESULT = {
    "category_code": "C004",
    "confidence": 0.91,
    "extracted_fields": {
        "issue": "Irregular water supply",
        "location": "Ward 4",
        "department_hint": "Water Supply Department",
    },
    "missing_fields": [],
}

GEMINI_SCHEMA = {"type": "OBJECT"}
GROQ_SCHEMA = {"type": "object"}


def parse_json(text):
    return json.loads(text)


class AIProviderFailoverTests(unittest.TestCase):
    def test_generation_retry_recovers_from_transient_503(self):
        operation = unittest.mock.Mock(side_effect=[
            type("ServiceUnavailable", (Exception,), {"status_code": 503})("busy"),
            "ok",
        ])
        with patch.dict(os.environ, {
            "GRIEVSATHI_GENERATION_MAX_RETRIES": "2",
            "GRIEVSATHI_GENERATION_RETRY_BASE_SECONDS": "1",
        }), patch("app.ai.provider_manager.time.sleep") as sleep, patch(
            "app.ai.provider_manager.random.uniform", return_value=0
        ):
            result = _call_with_generation_retries(
                operation, operation_name="test_generation"
            )
        self.assertEqual(result, "ok")
        self.assertEqual(operation.call_count, 2)
        sleep.assert_called_once_with(1)

    def test_generation_retry_does_not_retry_bad_request(self):
        operation = unittest.mock.Mock(side_effect=type(
            "BadRequest", (Exception,), {"status_code": 400}
        )("invalid"))
        with patch.dict(os.environ, {
            "GRIEVSATHI_GENERATION_MAX_RETRIES": "2",
        }), patch("app.ai.provider_manager.time.sleep") as sleep:
            with self.assertRaises(Exception):
                _call_with_generation_retries(
                    operation, operation_name="test_generation"
                )
        self.assertEqual(operation.call_count, 1)
        sleep.assert_not_called()

    def test_retry_classifier_recognizes_wrapped_503(self):
        wrapped = RuntimeError("provider wrapper")
        wrapped.__cause__ = type(
            "ServerError", (Exception,), {"code": "503"}
        )("busy")
        self.assertTrue(_is_retryable_generation_error(wrapped))

    def test_generation_summary_supports_civic_relevance_schema(self):
        summary = _safe_generation_summary({
            "is_civic_grievance": True,
            "relevance_status": "in_scope",
            "matched_domain": "Water Supply",
            "relevance_reason": "Public water supply issue",
        })
        self.assertEqual(summary, {
            "is_civic_grievance": True,
            "relevance_status": "in_scope",
            "matched_domain": "Water Supply",
        })
        self.assertNotIn("category_code", summary)
        self.assertNotIn("confidence", summary)
        self.assertNotIn("urgency", summary)

    def test_gemini_success_does_not_call_groq(self):
        with patch.dict(
            os.environ,
            {"GEMINI_API_KEY": "gemini-test", "GROQ_API_KEY": "groq-test"},
            clear=True,
        ), patch("app.ai.provider_manager.genai.Client") as gemini_client, patch(
            "app.ai.provider_manager.Groq"
        ) as groq_client:
            gemini_client.return_value.models.generate_content.return_value.text = (
                json.dumps(VALID_RESULT)
            )

            result, provider, fallback_reason = generate_intake_result(
                prompt="test grievance",
                gemini_response_schema=GEMINI_SCHEMA,
                groq_json_schema=GROQ_SCHEMA,
                parse_and_validate=parse_json,
            )

            self.assertEqual(result["category_code"], "C004")
            self.assertEqual(provider, "gemini")
            self.assertIsNone(fallback_reason)
            groq_client.assert_not_called()

    def test_groq_is_used_when_gemini_call_fails(self):
        with patch.dict(
            os.environ,
            {"GEMINI_API_KEY": "gemini-test", "GROQ_API_KEY": "groq-test"},
            clear=True,
        ), patch("app.ai.provider_manager.genai.Client") as gemini_client, patch(
            "app.ai.provider_manager.Groq"
        ) as groq_client:
            gemini_client.return_value.models.generate_content.side_effect = (
                TimeoutError("Gemini timed out")
            )
            groq_client.return_value.chat.completions.create.return_value.choices = [
                type(
                    "Choice",
                    (),
                    {
                        "message": type(
                            "Message",
                            (),
                            {"content": json.dumps(VALID_RESULT)},
                        )()
                    },
                )()
            ]

            result, provider, fallback_reason = generate_intake_result(
                prompt="test grievance",
                gemini_response_schema=GEMINI_SCHEMA,
                groq_json_schema=GROQ_SCHEMA,
                parse_and_validate=parse_json,
            )

            self.assertEqual(result["category_code"], "C004")
            self.assertEqual(provider, "groq")
            self.assertEqual(fallback_reason, "TimeoutError")
            groq_client.return_value.chat.completions.create.assert_called_once()

    def test_groq_is_used_when_gemini_output_is_invalid(self):
        with patch.dict(
            os.environ,
            {"GEMINI_API_KEY": "gemini-test", "GROQ_API_KEY": "groq-test"},
            clear=True,
        ), patch("app.ai.provider_manager.genai.Client") as gemini_client, patch(
            "app.ai.provider_manager.Groq"
        ) as groq_client:
            gemini_client.return_value.models.generate_content.return_value.text = (
                "not valid JSON"
            )
            groq_client.return_value.chat.completions.create.return_value.choices = [
                type(
                    "Choice",
                    (),
                    {
                        "message": type(
                            "Message",
                            (),
                            {"content": json.dumps(VALID_RESULT)},
                        )()
                    },
                )()
            ]

            result, provider, fallback_reason = generate_intake_result(
                prompt="test grievance",
                gemini_response_schema=GEMINI_SCHEMA,
                groq_json_schema=GROQ_SCHEMA,
                parse_and_validate=parse_json,
            )

            self.assertEqual(result["category_code"], "C004")
            self.assertEqual(provider, "groq")
            self.assertEqual(fallback_reason, "JSONDecodeError")

    def test_groq_is_used_when_gemini_key_is_missing(self):
        with patch.dict(
            os.environ,
            {"GEMINI_API_KEY": "", "GROQ_API_KEY": "groq-test"},
            clear=True,
        ), patch("app.ai.provider_manager.Groq") as groq_client:
            groq_client.return_value.chat.completions.create.return_value.choices = [
                type(
                    "Choice",
                    (),
                    {
                        "message": type(
                            "Message",
                            (),
                            {"content": json.dumps(VALID_RESULT)},
                        )()
                    },
                )()
            ]

            result, provider, fallback_reason = generate_intake_result(
                prompt="test grievance",
                gemini_response_schema=GEMINI_SCHEMA,
                groq_json_schema=GROQ_SCHEMA,
                parse_and_validate=parse_json,
            )

            self.assertEqual(result["category_code"], "C004")
            self.assertEqual(provider, "groq")
            self.assertEqual(fallback_reason, "GEMINI_API_KEY_NOT_CONFIGURED")

    def test_both_provider_failures_raise_safe_error(self):
        with patch.dict(
            os.environ,
            {"GEMINI_API_KEY": "gemini-test", "GROQ_API_KEY": "groq-test"},
            clear=True,
        ), patch("app.ai.provider_manager.genai.Client") as gemini_client, patch(
            "app.ai.provider_manager.Groq"
        ) as groq_client:
            gemini_client.return_value.models.generate_content.side_effect = (
                TimeoutError("Gemini timed out")
            )
            groq_client.return_value.chat.completions.create.side_effect = (
                TimeoutError("Groq timed out")
            )

            with self.assertRaises(AIProviderError) as context:
                generate_intake_result(
                    prompt="test grievance",
                    gemini_response_schema=GEMINI_SCHEMA,
                    groq_json_schema=GROQ_SCHEMA,
                    parse_and_validate=parse_json,
                )

            self.assertIn("Gemini intake failed", str(context.exception))
            self.assertIn("Groq fallback failed", str(context.exception))


if __name__ == "__main__":
    unittest.main()
