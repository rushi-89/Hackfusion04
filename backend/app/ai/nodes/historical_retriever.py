"""Retrieve privacy-safe, verified-real historical precedents as supporting evidence only."""
import logging
from collections import Counter

from app.services.history_provenance import verified_real_history_filter
from app.security.untrusted_input import (
    detect_untrusted_instructions,
    merge_retrieved_case_findings,
    redact_personal_identifiers,
)

from app.ai.embeddings import EMBEDDING_MODEL, embed_text
from app.ai.state import GrievanceState
from app.database import SessionLocal
from app.models.grievance_history import GrievanceHistory

logger = logging.getLogger(__name__)
DEFAULT_TOP_K = 5
MIN_SIMILARITY = 0.35


def _query_text(state: GrievanceState) -> str:
    title = str(state.get("title") or "").strip()
    description = str(state.get("description") or "").strip()
    extracted = state.get("extracted_fields") or {}
    issue = str(extracted.get("issue") or "").strip()
    return "\n".join(part for part in (title, description, issue) if part)


def _rationale(case: GrievanceHistory, score: float, query_category: str | None) -> str:
    reasons = [f"Semantic complaint similarity is {score:.0%} (cosine similarity)."]
    if query_category and case.category_code:
        if query_category == case.category_code:
            reasons.append("The official category code also matches.")
        else:
            reasons.append("The category differs, so this case is contextual precedent only.")
    if case.resolution_text:
        reasons.append("A recorded resolution is available for comparison.")
    else:
        reasons.append("No recorded resolution is available; use only as an issue precedent.")
    return " ".join(reasons)


def _build_summary(cases: list[dict]) -> str:
    if not cases:
        return "No privacy-eligible historical precedents met the similarity threshold."
    categories = Counter(
        item.get("category") or item.get("category_code") or "Unclassified"
        for item in cases
    )
    resolved = [item for item in cases if item.get("resolution_text")]
    common = ", ".join(f"{name} ({count})" for name, count in categories.most_common(3))
    resolution_notes = [
        f'{item.get("category") or item.get("category_code")}: {item["resolution_text"]}'
        for item in resolved[:3]
    ]
    summary = f"Retrieved {len(cases)} similar privacy-eligible historical cases. Common categories: {common}."
    if resolution_notes:
        summary += " Recorded precedent resolutions: " + " | ".join(resolution_notes)
    return summary[:2400]


def historical_retriever(state: GrievanceState, db=None, top_k: int = DEFAULT_TOP_K) -> GrievanceState:
    """Populate similar_grievances; retrieval failures never decide or block a case."""
    text = _query_text(state)
    state["similar_grievances"] = []
    state["historical_evidence_summary"] = (
        "Historical cases are supporting evidence only and must not determine category, "
        "sensitivity, routing, review, or closure."
    )
    state["historical_retrieval_status"] = "unavailable"
    state.pop("historical_retrieval_error_type", None)

    if len(text) < 10:
        state["historical_retrieval_status"] = "skipped_insufficient_text"
        return state

    session = db or SessionLocal()
    should_close = db is None
    try:
        vector = embed_text(text, task_type="RETRIEVAL_QUERY")
        distance = GrievanceHistory.embedding.cosine_distance(vector)
        records = (
            session.query(GrievanceHistory, distance.label("distance"))
            .filter(
                GrievanceHistory.embedding.isnot(None),
                GrievanceHistory.sensitive.is_(False),
                GrievanceHistory.identity_hiding.is_(False),
                verified_real_history_filter(GrievanceHistory.data_origin),
            )
            .order_by(distance)
            .limit(max(1, min(int(top_k), 10)))
            .all()
        )

        matches = []
        query_category = state.get("category_code")
        for case, raw_distance in records:
            score = max(0.0, min(1.0, 1.0 - float(raw_distance)))
            if score < MIN_SIMILARITY:
                continue
            broad_location = ", ".join(
                part for part in (case.broad_location_locality, case.broad_location_taluka)
                if part
            )
            case_text = " ".join(part for part in (case.complaint_text or "", case.resolution_text or "") if part)
            security_codes = detect_untrusted_instructions(case_text)
            matches.append({
                "grievance_code": case.grievance_code,
                "complaint_excerpt": redact_personal_identifiers((case.complaint_text or "")[:280]),
                "category_code": case.category_code,
                "category": case.category,
                "subcategory": case.subcategory,
                "department_code": case.department_code,
                "broad_location": broad_location,
                "status": case.status,
                "resolution_text": redact_personal_identifiers((case.resolution_text or "")[:600]),
                "security_signal_codes": security_codes,
                "contains_untrusted_instructions": bool(security_codes),
                "resolution_date": case.resolution_date.isoformat() if case.resolution_date else None,
                "sla_days": case.sla_days,
                "similarity_score": round(score, 4),
                "similarity_percent": round(score * 100, 1),
                "evidence_rationale": _rationale(case, score, query_category),
                "is_supporting_evidence_only": True,
                "verified_real_source": True,
            })

        state["similar_grievances"] = matches
        state["security_assessment"] = merge_retrieved_case_findings(state.get("security_assessment"), matches)
        state["historical_evidence_summary"] = _build_summary(matches)
        state["historical_retrieval_status"] = "completed"
        state["historical_embedding_model"] = EMBEDDING_MODEL
        state["audit_actions"] = state.get("audit_actions", [])
        state["audit_actions"].append({
            "agent": "Historical Case Retriever",
            "action": "Retrieved privacy-filtered semantic precedents",
            "retrieved_count": len(matches),
            "top_k": max(1, min(int(top_k), 10)),
            "minimum_similarity": MIN_SIMILARITY,
            "decision_authority": "supporting_evidence_only",
        })
    except Exception as exc:
        logger.warning("Historical case retrieval unavailable: %s", type(exc).__name__)
        state["similar_grievances"] = []
        state["historical_retrieval_status"] = "unavailable"
        # Record only the exception class; never expose provider/database messages.
        state["historical_retrieval_error_type"] = type(exc).__name__
        cause = exc.__cause__
        state["historical_retrieval_cause_type"] = type(cause).__name__ if cause else None
        state["historical_retrieval_error"] = (
            "Historical evidence could not be loaded; the normal intake and policy workflow continues."
        )
        state.setdefault("audit_actions", []).append({
            "agent": "Historical Case Retriever",
            "action": "Retrieval unavailable; no decision impact",
            "decision_authority": "supporting_evidence_only",
        })
    finally:
        if should_close:
            session.close()
    return state
