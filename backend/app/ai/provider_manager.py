import logging
import os
from typing import Callable

from dotenv import load_dotenv
from google import genai
from google.genai import types
from groq import Groq

from app.services.observability import observe_step, safe_update


logger = logging.getLogger(__name__)


class AIProviderError(RuntimeError):
    """Raised when neither configured AI provider can complete intake."""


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
                response = gemini_client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=gemini_response_schema,
                        max_output_tokens=max_output_tokens,
                    ),
                )
                parsed = parse_and_validate(response.text)
                safe_update(generation, output={
                    "category_code": parsed.get("category_code"),
                    "confidence": parsed.get("confidence"),
                    "urgency": parsed.get("urgency"),
                })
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
                            "You are the GrievSathi multilingual grievance intake "
                            "assistant. Return only a JSON object matching the "
                            "provided schema. Do not include Markdown or extra text."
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
