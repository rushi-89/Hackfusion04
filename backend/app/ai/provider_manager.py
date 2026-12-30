import logging
import os
import random
import time
from typing import Callable

from dotenv import load_dotenv
from google import genai
from google.genai import types
from groq import Groq

from app.services.observability import observe_step, safe_update
from app.security.untrusted_input import UNTRUSTED_INPUT_SYSTEM_INSTRUCTION


logger = logging.getLogger(__name__)


class AIProviderError(RuntimeError):
    """Raised when neither configured AI provider can complete intake."""


def _is_retryable_generation_error(exc: Exception) -> bool:
    """Recognize transient HTTP/provider failures through wrapped exceptions."""
    pending = [exc]
    seen = set()
    while pending:
        current = pending.pop()
        if current is None or id(current) in seen:
            continue
        seen.add(id(current))
        status = (
            getattr(current, "status_code", None)
            or getattr(current, "code", None)
            or getattr(getattr(current, "response", None), "status_code", None)
        )
        try:
            if int(status) in {429, 500, 502, 503, 504}:
                return True
        except (TypeError, ValueError):
            pass
        name = type(current).__name__.lower()
        if any(token in name for token in (
            "timeout", "connectionerror", "connecterror", "temporarilyunavailable"
        )):
            return True
        pending.extend([getattr(current, "__cause__", None), getattr(current, "__context__", None)])
    return False


def _call_with_generation_retries(operation, *, operation_name: str):
    """Retry only transient Gemini failures with bounded exponential backoff and jitter."""
    max_retries = max(0, int(os.getenv("GRIEVSATHI_GENERATION_MAX_RETRIES", "2")))
    base_delay = max(0.1, float(os.getenv("GRIEVSATHI_GENERATION_RETRY_BASE_SECONDS", "1")))
    for attempt in range(max_retries + 1):
        try:
            return operation()
        except Exception as exc:
            if attempt >= max_retries or not _is_retryable_generation_error(exc):
                raise
            delay = base_delay * (2 ** attempt) + random.uniform(0, base_delay * 0.25)
            logger.warning(
                "Transient Gemini generation failure; retrying operation=%s "
                "attempt=%s error_type=%s delay_seconds=%.2f",
                operation_name, attempt + 1, type(exc).__name__, delay,
            )
            time.sleep(delay)


def _safe_generation_summary(parsed: dict) -> dict:
    """Return schema-specific, non-PII fields for intake or civic-gate traces."""
    allowed_fields = (
        "category_code", "confidence", "urgency",
        "is_civic_grievance", "relevance_status", "matched_domain",
    )
    return {key: parsed[key] for key in allowed_fields if key in parsed}


def generate_intake_result(
    prompt: str,
    gemini_response_schema: dict,
    groq_json_schema: dict,
    parse_and_validate: Callable[[str], dict],
    max_output_tokens: int = 512,
) -> tuple[dict, str, str | None]:
    """
    Run Gemini first and use Groq only if Gemini fails or returns invalid output.

    Both providers receive the same grievance prompt and must pass the same
    parser/validator before their result is accepted.
    """
    load_dotenv()

    gemini_api_key = os.getenv("GEMINI_API_KEY")
    groq_api_key = os.getenv("GROQ_API_KEY")
    gemini_failure = None

    if gemini_api_key:
        try:
            gemini_client = genai.Client(api_key=gemini_api_key)
            model_name = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
            with observe_step(
                "Gemini Intake Generation",
                input_data={"prompt_length": len(prompt), "output_token_limit": max_output_tokens},
                metadata={"provider": "gemini", "model": model_name},
                as_type="generation",
            ) as generation:
                response = _call_with_generation_retries(
                    lambda: gemini_client.models.generate_content(
                        model=model_name,
                        contents=prompt,
                        config=types.GenerateContentConfig(
                            response_mime_type="application/json",
                            response_schema=gemini_response_schema,
                            max_output_tokens=max_output_tokens,
                            system_instruction=UNTRUSTED_INPUT_SYSTEM_INSTRUCTION,
                        ),
                    ),
                    operation_name="generate_intake_result",
                )
                parsed = parse_and_validate(response.text)
                safe_update(generation, output=_safe_generation_summary(parsed))
            return parsed, "gemini", None
        except Exception as exc:
            gemini_failure = type(exc).__name__
            logger.warning(
                "Gemini intake failed (%s); attempting Groq fallback.",
                gemini_failure,
            )
    else:
        gemini_failure = "GEMINI_API_KEY_NOT_CONFIGURED"
        logger.warning(
            "GEMINI_API_KEY is not configured; attempting Groq fallback."
        )

    if not groq_api_key:
        raise AIProviderError(
            "Gemini intake failed and GROQ_API_KEY is not configured."
        )

    try:
        groq_client = Groq(api_key=groq_api_key)
        model_name = os.getenv("GROQ_MODEL", "openai/gpt-oss-20b")
        with observe_step(
            "Groq Intake Fallback Generation",
            input_data={"prompt_length": len(prompt), "output_token_limit": max_output_tokens},
            metadata={"provider": "groq", "model": model_name, "fallback": True},
            as_type="generation",
        ) as generation:
            response = groq_client.chat.completions.create(
                model=model_name,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            UNTRUSTED_INPUT_SYSTEM_INSTRUCTION
                            + chr(10) + chr(10) + "You are the GrievSathi multilingual grievance intake assistant. "
                            + "Return only a JSON object matching the provided schema. "
                            + "Do not include Markdown or extra text."
                        ),
                    },
                    {"role": "user", "content": prompt},
                ],
                response_format={
                    "type": "json_schema",
                    "json_schema": {
                        "name": "grievance_intake",
                        "strict": True,
                        "schema": groq_json_schema,
                    },
                },
                max_completion_tokens=max_output_tokens,
            )

            if not response.choices:
                raise ValueError("Groq returned no completion choices.")

            response_text = response.choices[0].message.content
            parsed = parse_and_validate(response_text)
            safe_update(generation, output=_safe_generation_summary(parsed))
        return parsed, "groq", gemini_failure

    except Exception as exc:
        groq_failure = type(exc).__name__
        logger.error(
            "Groq fallback failed (%s) after Gemini failure (%s).",
            groq_failure,
            gemini_failure or "unknown",
        )
        raise AIProviderError(
            "Gemini intake failed "
            f"({gemini_failure or 'unknown error'}); "
            f"Groq fallback failed ({groq_failure})."
        ) from exc
