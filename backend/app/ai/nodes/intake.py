import json
import os

from dotenv import load_dotenv
from google import genai
from google.genai import types

from app.ai.state import GrievanceState
from app.database import SessionLocal
from app.models.grievance_category import GrievanceCategory

load_dotenv()


def _parse_json_response(response_text: str) -> dict:
    """Parse Gemini JSON while tolerating a surrounding Markdown code fence."""
    text = (response_text or "").strip()
    if not text:
        raise ValueError("Gemini returned an empty response.")

    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()

    try:
        result = json.loads(text)
    except json.JSONDecodeError:
        # Keep a defensive fallback for SDK/provider responses with brief
        # introductory text around an otherwise valid JSON object.
        start = text.find("{")
        end = text.rfind("}")
        if start < 0 or end <= start:
            raise ValueError("Gemini did not return a valid JSON object.")
        result = json.loads(text[start:end + 1])

    if not isinstance(result, dict):
        raise ValueError("Gemini response must be a JSON object.")
    return result


def intake_agent(state: GrievanceState) -> GrievanceState:
    """
    Extract complaint details and select an ID from the official category master.
    The model cannot invent category names or codes.
    """
    title = str(state.get("title", "")).strip()
    description = str(state.get("description", "")).strip()
    location = str(state.get("location", "")).strip()

    db = SessionLocal()
    try:
        categories = db.query(GrievanceCategory).order_by(
            GrievanceCategory.category_code
        ).all()
        category_catalog = [
            {
                "category_code": category.category_code,
                "category": category.category,
                "subcategory": category.subcategory,
                "department": category.responsible_department,
            }
            for category in categories
        ]
    except Exception as exc:
        state.setdefault("errors", []).append(
            f"Unable to load the official grievance category list: {exc}"
        )
        state["ai_category"] = ""
        return state
    finally:
        db.close()

    if not category_catalog:
        state.setdefault("errors", []).append(
            "The official grievance category master is empty."
        )
        state["ai_category"] = ""
        return state

    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        state.setdefault("errors", []).append(
            "GEMINI_API_KEY is not configured on the backend."
        )
        state["ai_category"] = ""
        return state

    category_codes = [item["category_code"] for item in category_catalog]
    allowed_codes = category_codes + ["NO_MATCH"]

    prompt = f"""
You are the grievance classification agent for GrievSathi.

Understand the citizen's complaint in Marathi, Hindi, English, or a mixture of these languages. Do not require translation and do not penalize spelling variations, transliteration, or regional wording. Interpret the actual issue, then choose the single best official category from the supplied master. The category and subcategory names are authoritative.

OFFICIAL CATEGORY MASTER:
{json.dumps(category_catalog, ensure_ascii=False)}

CITIZEN COMPLAINT:
Title: {title}
Description: {description}
Location: {location}

Return a JSON object with:
- category_code: exactly one category_code from the official master, or "NO_MATCH"
- confidence: a number from 0.0 to 1.0 representing confidence in the selection
- extracted_fields: object with issue, location, and department_hint strings
- missing_fields: array of missing information

Rules:
- Never invent or modify a category code.
- The title, description, and location may be in Marathi (Devanagari), Hindi (Devanagari), English, or mixed language.
- Preserve the citizen's original wording; do not translate or rewrite the complaint.
- Select the most specific applicable subcategory.
- Use "NO_MATCH" only when the complaint is outside the official master or
  does not contain enough information to identify a category safely.
- Do not use "NO_MATCH" merely because a complaint needs human approval.
- Sensitive categories must still be selected when they are the best match;
  their policy will trigger the required human review separately.
- Do not invent facts. Return only the JSON object.
"""

    response_schema = {
        "type": "OBJECT",
        "properties": {
            "category_code": {
                "type": "STRING",
                "enum": allowed_codes,
            },
            "confidence": {"type": "NUMBER"},
            "extracted_fields": {
                "type": "OBJECT",
                "properties": {
                    "issue": {"type": "STRING"},
                    "location": {"type": "STRING"},
                    "department_hint": {"type": "STRING"},
                },
                "required": ["issue", "location", "department_hint"],
            },
            "missing_fields": {
                "type": "ARRAY",
                "items": {"type": "STRING"},
            },
        },
        "required": [
            "category_code",
            "confidence",
            "extracted_fields",
            "missing_fields",
        ],
    }

    try:
        client = genai.Client(api_key=api_key)
        response = client.models.generate_content(
            model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"),
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=response_schema,
                max_output_tokens=512,
            ),
        )

        result = _parse_json_response(response.text)
        selected_code = str(result.get("category_code", "")).strip().upper()
        confidence = float(result.get("confidence", 0.0))
        confidence = max(0.0, min(1.0, confidence))

        state["confidence"] = confidence
        state["extracted_fields"] = result.get("extracted_fields", {})
        state["missing_fields"] = result.get("missing_fields", [])

        if selected_code == "NO_MATCH" or selected_code not in category_codes:
            state["ai_category"] = ""
            state.pop("category_code", None)
            state["category_match_status"] = "unmatched"
            state["category_match_details"] = {
                "reason": "The AI could not safely select an official category."
            }
            return state

        if confidence < 0.55:
            selected_category = next(
                item for item in category_catalog
                if item["category_code"] == selected_code
            )
            state["ai_category"] = (
                f'{selected_category["category"]} / '
                f'{selected_category["subcategory"]}'
            )
            state.pop("category_code", None)
            state["category_match_status"] = "ambiguous"
            state["category_match_details"] = {
                "category_code": selected_code,
                "category": selected_category["category"],
                "subcategory": selected_category["subcategory"],
                "reason": "The AI confidence was below the safe matching threshold.",
            }
            return state

        selected_category = next(
            item for item in category_catalog
            if item["category_code"] == selected_code
        )
        state["category_code"] = selected_code
        state["ai_category"] = (
            f'{selected_category["category"]} / '
            f'{selected_category["subcategory"]}'
        )
        state["category_match_status"] = "matched"

    except Exception as exc:
        state["ai_category"] = ""
        state.pop("category_code", None)
        state.setdefault("errors", []).append(
            f"Intake Agent error: {str(exc)}"
        )

    return state
