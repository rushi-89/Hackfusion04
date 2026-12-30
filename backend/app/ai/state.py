from typing import TypedDict, Any


class GrievanceState(TypedDict, total=False):

    # Original grievance information
    grievance_id: int
    citizen_id: int
    title: str
    description: str
    category_code: str
    location: str

    # Intake Agent
    extracted_fields: dict[str, Any]
    ai_category: str
    confidence: float
    missing_fields: list[str]
    urgency: str
    ai_provider: str
    ai_fallback_reason: str

    # Memory and RAG Agent
    similar_grievances: list[dict[str, Any]]
    historical_evidence_summary: str
    historical_retrieval_status: str
    historical_retrieval_error: str
    historical_embedding_model: str

    # Duplicate Detection Agent
    is_duplicate: bool
    duplicate_candidates: list[dict[str, Any]]

    # Policy and Compliance Agent
    is_sensitive: bool
    identity_hiding: bool
    policy_flags: list[str]
    requires_human_review: bool
    human_review_reason: str
    security_assessment: dict[str, Any]

    # Prediction Agent
    sla_days: int
    sla_risk: str

    # Action and Resolution Agent
    recommended_department_id: int
    recommended_action: str
    final_status: str

    # Workflow tracking
    errors: list[str]
    audit_actions: list[dict[str, Any]]

    auto_resolution_allowed: bool
    policy_category: str
    policy_note: str
    policy_version_id: int
    policy_version: str

    category_match_status: str
    category_match_details: dict

    # Civic relevance gate
    is_civic_grievance: bool
    civic_relevance_status: str
    civic_relevance_reason: str
    civic_matched_domain: str
    civic_relevance_provider: str

    # Evidence-grounded multi-department impact analysis (recommendations only).
    multi_department_impacts: list[dict[str, Any]]
    multi_department_suggested_dependencies: list[dict[str, Any]]
    multi_department_detection_status: str
    multi_department_detection_error: str
    multi_department_ai_provider: str
    multi_department_fallback_reason: str
    is_multi_department: bool | None
