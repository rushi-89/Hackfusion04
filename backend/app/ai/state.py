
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

    # Memory and RAG Agent
    similar_grievances: list[dict[str, Any]]

    # Duplicate Detection Agent
    is_duplicate: bool
    duplicate_candidates: list[dict[str, Any]]

    # Policy and Compliance Agent
    is_sensitive: bool
    identity_hiding: bool
    policy_flags: list[str]
    requires_human_review: bool
    human_review_reason: str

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
    policy_category:str
    policy_note: str
    
    category_match_status: str
    category_match_details: dict