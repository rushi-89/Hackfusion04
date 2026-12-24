from app.ai.nodes.intake import intake_agent
from app.ai.nodes.category_matcher import category_matcher
from app.ai.nodes.historical_retriever import historical_retriever
from app.ai.nodes.policy import policy_agent
from app.services.observability import observe_step, safe_update


def _run_step(name: str, agent, state: dict, output_builder) -> dict:
    """Run one existing agent and capture only a privacy-safe result summary."""
    with observe_step(
        name,
        input_data={
            "grievance_id": state.get("grievance_id"),
            "title_length": len(str(state.get("title", ""))),
            "description_length": len(str(state.get("description", ""))),
            "category_code": state.get("category_code"),
        },
        metadata={"component": "grievsathi_ai_pipeline"},
        as_type="agent",
    ) as observation:
        state = agent(state)
        safe_update(observation, output=output_builder(state))
        return state


def grievance_pipeline(state: dict) -> dict:
    """
    Execute the existing GrievSathi AI pipeline with nested Langfuse observations.

    Historical precedents remain supporting evidence only. Complaint text,
    location, citizen identifiers, and retrieved excerpts are never sent to
    Langfuse by this instrumentation.
    """
    print("\n========== HISTORICAL CASE RETRIEVER ==========")
    state = _run_step(
        "Historical RAG Retrieval",
        historical_retriever,
        state,
        lambda s: {
            "status": s.get("historical_retrieval_status", "unavailable"),
            "error_type": s.get("historical_retrieval_error_type"),
            "cause_type": s.get("historical_retrieval_cause_type"),
            "retrieved_count": len(s.get("similar_grievances", [])),
            "matches": [
                {
                    "grievance_code": item.get("grievance_code"),
                    "category_code": item.get("category_code"),
                    "similarity_percent": item.get("similarity_percent"),
                    "has_recorded_resolution": bool(item.get("resolution_text")),
                }
                for item in s.get("similar_grievances", [])[:5]
            ],
            "decision_authority": "supporting_evidence_only",
        },
    )

    print("\n========== INTAKE AGENT ==========")
    state = _run_step(
        "Intake Agent",
        intake_agent,
        state,
        lambda s: {
            "category_code": s.get("category_code"),
            "confidence": s.get("confidence"),
            "urgency": s.get("urgency"),
            "missing_field_count": len(s.get("missing_fields", [])),
            "provider": s.get("ai_provider"),
            "fallback_used": bool(s.get("ai_fallback_reason")),
        },
    )

    print("\n========== CATEGORY MATCHER ==========")
    state = _run_step(
        "Category Matcher",
        category_matcher,
        state,
        lambda s: {
            "status": s.get("category_match_status"),
            "category_code": s.get("category_code"),
            "match_method": (s.get("category_match_details") or {}).get("match_method"),
        },
    )

    print("\n========== POLICY AGENT ==========")
    state = _run_step(
        "Policy Agent",
        policy_agent,
        state,
        lambda s: {
            "decision": s.get("policy_decision"),
            "policy_version": s.get("policy_version"),
            "policy_flags": s.get("policy_flags", []),
            "requires_human_review": bool(s.get("requires_human_review")),
            "auto_resolution_allowed": bool(s.get("auto_resolution_allowed")),
            "is_sensitive": bool(s.get("is_sensitive")),
            "identity_hiding": bool(s.get("identity_hiding")),
            "human_review_reason": s.get("human_review_reason", ""),
        },
    )

    return state
