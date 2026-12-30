import logging
import math
import re
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified
from sqlalchemy import or_
from rapidfuzz import fuzz

from app.ai.pipeline import grievance_pipeline
from app.ai.nodes.intake import intake_agent
from app.ai.nodes.civic_relevance import civic_relevance_gate
from app.ai.nodes.policy import policy_agent
from app.ai.nodes.multi_department_impact import multi_department_impact_agent
from app.ai.nodes.historical_retriever import historical_retriever
from app.database import get_db
from app.dependencies import get_current_user
from app.models.grievance import Grievance
from app.models.user import User
from app.models.role_profiles import DepartmentAdmin, Officer, SystemAdmin
from app.models.grievance_category import GrievanceCategory
from app.models.policy_version import PolicyFormField, PolicyVersion, PolicyVersionCategory
from app.models.incident import Incident
from app.models.workflow import GrievanceSupporter, Notification
from app.models.grievance_attachment import GrievanceAttachment
from app.services.incident_clustering import cluster_grievance
from app.services.incident_notifications import notify_incident_citizens
from app.services.human_review_triage import score_human_review_item
from app.services.automation_outbox import dispatch_automation_event
from app.services.grievance_email_events import queue_grievance_submission_email_event
from app.schemas.grievance import GrievanceCreate, GrievanceResponse
from app.services.observability import current_trace_context, observe_step, safe_update, trace_grievance_submission
from app.security.untrusted_input import apply_security_policy, assess_citizen_complaint


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/grievances", tags=["Grievances"])


class GrievanceReviewResponseRequest(BaseModel):
    response: str = Field(min_length=10, max_length=3000)
    photo_attachment_id: int | None = None


def _check_civic_relevance(state: dict, db: Session) -> dict:
    """Run the scope gate before intake, classification, or grievance creation."""
    try:
        with observe_step(
            "Civic Relevance Gate",
            input_data={
                "title_length": len(str(state.get("title", ""))),
                "description_length": len(str(state.get("description", ""))),
                "has_location": bool(state.get("location")),
            },
            metadata={"component": "submission_validation"},
            as_type="guardrail",
        ) as observation:
            result = civic_relevance_gate(state, db)
            safe_update(observation, output={
                "status": result.get("civic_relevance_status"),
                "matched_domain": result.get("civic_matched_domain"),
                "provider": result.get("civic_relevance_provider"),
            })
            return result
    except Exception as exc:
        logger.exception("Civic relevance verification failed.")
        raise HTTPException(
            status_code=503,
            detail="We could not verify whether this is a public-service grievance. Please try again.",
        ) from exc


def _run_historical_retriever(state: dict, db: Session) -> dict:
    with observe_step(
        "Historical RAG Retrieval (manual category path)",
        input_data={"title_length": len(str(state.get("title", ""))), "description_length": len(str(state.get("description", "")))},
        metadata={"decision_authority": "supporting_evidence_only"},
        as_type="retriever",
    ) as observation:
        result = historical_retriever(state, db=db)
        safe_update(observation, output={
            "status": result.get("historical_retrieval_status"),
            "error_type": result.get("historical_retrieval_error_type"),
            "cause_type": result.get("historical_retrieval_cause_type"),
            "retrieved_count": len(result.get("similar_grievances", [])),
            "decision_authority": "supporting_evidence_only",
        })
        return result


def _run_multi_department_impact_agent(state: dict) -> dict:
    """Analyse affected services before the authoritative policy guard runs."""
    with observe_step(
        "Multi-Department Impact Detection",
        input_data={
            "title_length": len(str(state.get("title", ""))),
            "description_length": len(str(state.get("description", ""))),
            "category_code": state.get("category_code"),
        },
        metadata={
            "component": "multi_department_impact_detection",
            "decision_authority": "human_review_required",
        },
        as_type="agent",
    ) as observation:
        result = multi_department_impact_agent(state)
        safe_update(observation, output={
            "status": result.get("multi_department_detection_status"),
            "department_codes": [
                item.get("department_code")
                for item in result.get("multi_department_impacts", [])
            ],
            "impact_count": len(result.get("multi_department_impacts", [])),
            "suggested_dependency_count": len(
                result.get("multi_department_suggested_dependencies", [])
            ),
            "is_multi_department": result.get("is_multi_department"),
        })
        return result


def _run_policy_agent(state: dict) -> dict:
    state = _run_multi_department_impact_agent(state)
    with observe_step(
        "Policy Agent",
        input_data={"category_code": state.get("category_code"), "confidence": state.get("confidence")},
        metadata={"component": "policy_guard"},
        as_type="agent",
    ) as observation:
        result = policy_agent(state)
        safe_update(observation, output={
            "decision": result.get("policy_decision"),
            "policy_version": result.get("policy_version"),
            "policy_flags": result.get("policy_flags", []),
            "requires_human_review": bool(result.get("requires_human_review")),
            "auto_resolution_allowed": bool(result.get("auto_resolution_allowed")),
            "human_review_reason": result.get("human_review_reason", ""),
        })
        return result


def _civic_relevance_block_message(state: dict) -> str:
    reason = str(state.get("civic_relevance_reason") or "").strip()
    status = state.get("civic_relevance_status")
    if status == "out_of_scope":
        message = (
            "This appears to be a personal or private issue, not a public-service grievance. "
            "GrievSathi accepts complaints about public services and civic infrastructure."
        )
    else:
        message = (
            "Please clarify which public service or public facility is affected and where. "
            "GrievSathi can process the complaint once its civic relevance is clear."
        )
    return f"{message} {reason}".strip()


def get_visible_grievances(db: Session, user: User):
    """Apply server-side grievance visibility for the four canonical roles."""
    query = db.query(Grievance)
    if user.role == "system_admin":
        return query
    if user.role == "department_admin":
        profile = db.query(DepartmentAdmin).filter(DepartmentAdmin.user_id == user.id).first()
        if not profile:
            raise HTTPException(status_code=403, detail="Department admin profile is missing.")
        return query.filter(Grievance.department_id == profile.department_id, Grievance.status != "pending_review")
    if user.role == "officer":
        profile = db.query(Officer).filter(Officer.user_id == user.id).first()
        if not profile:
            raise HTTPException(status_code=403, detail="Officer profile is missing.")
        return query.filter(Grievance.assigned_officer_id == user.id, Grievance.status != "pending_review")
    if user.role == "citizen":
        supported_ids = db.query(GrievanceSupporter.grievance_id).filter(GrievanceSupporter.citizen_id == user.id)
        return query.filter(or_(Grievance.citizen_id == user.id, Grievance.id.in_(supported_ids)))
    raise HTTPException(status_code=403, detail="You are not authorized to access grievances.")


def _similarity_score(title: str, description: str, location: str, grievance: Grievance) -> int:
    incoming_text = f"{title} {description}".strip().lower()
    existing_text = f"{grievance.title} {grievance.description}".strip().lower()
    text_score = fuzz.token_set_ratio(incoming_text, existing_text)
    location_score = fuzz.token_set_ratio(location.lower(), (grievance.location or "").lower())
    return round(text_score * 0.75 + location_score * 0.25)

def _find_same_citizen_duplicate(
    db: Session,
    citizen_id: int,
    data: GrievanceCreate,
) -> tuple[Grievance, int] | None:
    """Find a high-confidence repeat of this citizen's own still-active report."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=30)
    candidates = (
        db.query(Grievance)
        .filter(
            Grievance.citizen_id == citizen_id,
            Grievance.created_at >= cutoff,
            Grievance.status.notin_(["resolved", "rejected", "closed", "cancelled"]),
        )
        .order_by(Grievance.created_at.desc())
        .limit(100)
        .all()
    )

    incoming_text = f"{data.title} {data.description}".strip().lower()
    incoming_location = (data.location or "").strip().lower()
    for candidate in candidates:
        if (
            data.category_code
            and candidate.category_code
            and data.category_code.strip().upper() != candidate.category_code.upper()
        ):
            continue
        existing_text = f"{candidate.title} {candidate.description}".strip().lower()
        text_score = fuzz.token_set_ratio(incoming_text, existing_text)
        if text_score < 95:
            continue

        has_gps = (
            data.latitude is not None and data.longitude is not None
            and candidate.latitude is not None and candidate.longitude is not None
        )
        if has_gps:
            from app.services.incident_clustering import _haversine_meters
            if _haversine_meters(
                data.latitude, data.longitude,
                candidate.latitude, candidate.longitude,
            ) > 250:
                continue
            location_score = 100
        else:
            location_score = fuzz.token_set_ratio(
                incoming_location, (candidate.location or "").strip().lower()
            )
            if location_score < 90:
                continue

        score = round(text_score * 0.8 + location_score * 0.2)
        if score >= 94:
            return candidate, score
    return None


@router.post("/similar")
def find_similar_grievances(data: GrievanceCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    if current_user.role != "citizen":
        raise HTTPException(status_code=403, detail="Only citizens can search for similar grievances.")
    candidates = db.query(Grievance).filter(
        Grievance.status.notin_(["pending_review", "resolved"]),
        Grievance.is_sensitive.is_(False), Grievance.identity_hiding.is_(False),
    ).order_by(Grievance.created_at.desc()).limit(250).all()
    matches = []
    for item in candidates:
        if item.citizen_id == current_user.id:
            continue
        score = _similarity_score(data.title, data.description, data.location, item)
        if score >= 58:
            count = db.query(GrievanceSupporter.id).filter(GrievanceSupporter.grievance_id == item.id).count()
            matches.append({"id": item.id, "title": item.title, "description": item.description[:500], "location": item.location, "status": item.status, "created_at": item.created_at, "similarity_score": score, "supporter_count": count + 1})
    matches.sort(key=lambda row: row["similarity_score"], reverse=True)
    return {"matches": matches[:5]}


@router.post("/{grievance_id}/support")
def support_existing_grievance(grievance_id: int, data: GrievanceCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    if current_user.role != "citizen":
        raise HTTPException(status_code=403, detail="Only citizens can support a grievance.")
    grievance = db.query(Grievance).filter(
        Grievance.id == grievance_id,
        Grievance.status.notin_(["pending_review", "resolved"]),
        Grievance.is_sensitive.is_(False), Grievance.identity_hiding.is_(False),
    ).first()
    if not grievance:
        raise HTTPException(status_code=404, detail="This grievance is not available for community support.")
    if grievance.citizen_id == current_user.id:
        raise HTTPException(status_code=409, detail="You are already the original complainant.")
    if _similarity_score(data.title, data.description, data.location, grievance) < 58:
        raise HTTPException(status_code=409, detail="This complaint does not match closely enough to support that grievance.")
    existing = db.query(GrievanceSupporter).filter(GrievanceSupporter.grievance_id == grievance.id, GrievanceSupporter.citizen_id == current_user.id).first()
    if existing:
        raise HTTPException(status_code=409, detail="You have already supported this grievance.")
    db.add(GrievanceSupporter(grievance_id=grievance.id, citizen_id=current_user.id))
    db.add(Notification(user_id=grievance.citizen_id, grievance_id=grievance.id, type="status", title="More citizens support your grievance", message=f"Another citizen has supported grievance #{grievance.id}."))
    db.commit()
    count = db.query(GrievanceSupporter.id).filter(GrievanceSupporter.grievance_id == grievance.id).count()
    return {"success": True, "grievance_id": grievance.id, "supporter_count": count + 1, "message": "Your support has been added to this community grievance."}


@router.post("/", response_model=GrievanceResponse, status_code=201)
@trace_grievance_submission
def create_grievance(
    grievance_data: GrievanceCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    background_tasks: BackgroundTasks = None,
):
    """Run AI intake; uncertain cases go to the System Admin review queue."""
    if current_user.role != "citizen":
        raise HTTPException(status_code=403, detail="Only citizens can submit grievances.")

    state = {
        "citizen_id": current_user.id,
        "title": grievance_data.title.strip(),
        "description": grievance_data.description.strip(),
        "location": grievance_data.location.strip(),
        "errors": [],
        "audit_actions": [],
    }
    # Treat complaint text as untrusted evidence before any AI processing.
    state["security_assessment"] = assess_citizen_complaint(
        state["title"], state["description"]
    )
    # Establish the security hold before any AI node sees the complaint.
    apply_security_policy(state)

    # This check is mandatory even when the citizen manually chooses a category.
    # Out-of-scope and unclear reports must not be stored or sent for admin review.
    state = _check_civic_relevance(state, db)
    if state.get("civic_relevance_status") != "in_scope":
        raise HTTPException(
            status_code=422,
            detail=_civic_relevance_block_message(state),
        )

    # Block only high-confidence repeats from the same citizen account.
    duplicate = _find_same_citizen_duplicate(db, current_user.id, grievance_data)
    if duplicate:
        existing, duplicate_score = duplicate
        raise HTTPException(
            status_code=409,
            detail=(
                f"This looks like a duplicate of your active grievance #{existing.id} "
                f"({existing.title}). Similarity: {duplicate_score}%. "
                "Open your existing grievance to follow its progress or add an update "
                "instead of submitting the same issue again. If this is a new or recurring "
                "incident, change the description and location details before submitting."
            ),
        )

    # A citizen may choose a category from the official master. Validate the
    # code server-side and still run policy checks before department routing.
    if grievance_data.category_code:
        selected_policy = db.query(PolicyVersion).filter(
            PolicyVersion.status == "active"
        ).first()
        if not selected_policy:
            raise HTTPException(status_code=503, detail="Active policy configuration is unavailable.")
        selected_category = db.query(PolicyVersionCategory).filter(
            PolicyVersionCategory.policy_version_id == selected_policy.id,
            PolicyVersionCategory.category_code == grievance_data.category_code.strip().upper()
        ).first()
        if not selected_category:
            raise HTTPException(status_code=422, detail="Please select a category included in the active policy version.")
        state["policy_version_id"] = selected_policy.id
        state["policy_version"] = selected_policy.version_code
        state["category_code"] = selected_category.category_code
        state["ai_category"] = f"{selected_category.category} / {selected_category.subcategory}"
        state["confidence"] = 1.0
        state["category_match_status"] = "matched"
        state["category_match_details"] = {
            "category_code": selected_category.category_code,
            "category": selected_category.category,
            "subcategory": selected_category.subcategory,
            "match_method": "citizen_selected_official_category",
        }
        state["audit_actions"].append({
            "agent": "Citizen Intake",
            "action": "Citizen selected an official grievance category",
            "category_code": selected_category.category_code,
        })
    else:
        try:
            state = grievance_pipeline(state)
        except Exception as exc:
            state.setdefault("errors", []).append(f"AI pipeline error: {exc}")
            state["requires_human_review"] = True
            state["category_match_status"] = "error"

    # Manual category selection bypasses the AI pipeline. Retrieve historical
    # precedents for that path as well, before policy evaluation. Retrieval is
    # supporting evidence only and never changes policy or routing decisions.
    if grievance_data.category_code or state.get("historical_retrieval_status") is None:
        state = _run_historical_retriever(state, db=db)

    # Policy remains authoritative; historical precedents are context only.
    if grievance_data.category_code or state.get("errors"):
        state = _run_policy_agent(state)

    # Re-apply after AI and policy steps so model output cannot clear a security hold.
    apply_security_policy(state)

    category = None
    category_code = state.get("category_code")
    if category_code and state.get("policy_version_id"):
        category = db.query(PolicyVersionCategory).filter(
            PolicyVersionCategory.policy_version_id == state["policy_version_id"],
            PolicyVersionCategory.category_code == category_code,
        ).first()

    requires_review = bool(
        state.get("requires_human_review")
        or state.get("errors")
        or not category
        or state.get("category_match_status") != "matched"
        or state.get("is_sensitive")
        or state.get("identity_hiding")
        or not state.get("auto_resolution_allowed")
    )
    if not category:
        category_code = None

    # Lock and validate against one active policy snapshot for this submission.
    # The lock prevents policy activation from switching the active version while
    # this request validates and persists its form data.
    active_policy = db.query(PolicyVersion).filter(
        PolicyVersion.status == "active"
    ).with_for_update().first()
    if not active_policy:
        raise HTTPException(status_code=503, detail="Active policy configuration is unavailable.")

    custom_form_data = grievance_data.custom_form_data or {}
    if not isinstance(custom_form_data, dict):
        raise HTTPException(status_code=422, detail="Submitted policy form data must be an object.")

    policy_version_id = active_policy.id
    if state.get("policy_version_id") not in (None, policy_version_id):
        raise HTTPException(
            status_code=409,
            detail="The policy changed while this grievance was being prepared. Please review and submit it again.",
        )

    form_fields = db.query(PolicyFormField).filter(
        PolicyFormField.policy_version_id == policy_version_id,
        PolicyFormField.is_active.is_(True),
        (PolicyFormField.category_code.is_(None))
        | (PolicyFormField.category_code == category_code),
    ).order_by(PolicyFormField.display_order, PolicyFormField.id).all()

    allowed_keys = {field.field_key for field in form_fields}
    unknown_keys = sorted(set(custom_form_data) - allowed_keys)
    if unknown_keys:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "Some submitted form fields are not part of the active policy.",
                "field_keys": unknown_keys,
            },
        )

    for field in form_fields:
        present = field.field_key in custom_form_data
        value = custom_form_data.get(field.field_key)
        is_empty = value is None or (isinstance(value, str) and not value.strip()) or value == []
        if field.is_required and (not present or is_empty):
            raise HTTPException(status_code=422, detail=f"{field.label} is required.")
        if not present or is_empty:
            continue

        config = field.validation_config or {}
        if not isinstance(config, dict):
            raise HTTPException(status_code=503, detail="The active policy contains an invalid form configuration.")

        if field.field_type in {"text", "textarea"}:
            if not isinstance(value, str):
                raise HTTPException(status_code=422, detail=f"{field.label} must be text.")
            if "min_length" in config and len(value) < config["min_length"]:
                raise HTTPException(status_code=422, detail=f"{field.label} must contain at least {config['min_length']} characters.")
            if "max_length" in config and len(value) > config["max_length"]:
                raise HTTPException(status_code=422, detail=f"{field.label} must contain no more than {config['max_length']} characters.")
            if field.field_type == "text" and config.get("pattern"):
                try:
                    matches_pattern = re.fullmatch(config["pattern"], value) is not None
                except (TypeError, re.error):
                    raise HTTPException(status_code=503, detail="The active policy contains an invalid form configuration.")
                if not matches_pattern:
                    raise HTTPException(status_code=422, detail=f"{field.label} has an invalid format.")
        elif field.field_type == "number":
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise HTTPException(status_code=422, detail=f"{field.label} must be a valid number.")
            if "min" in config and value < config["min"]:
                raise HTTPException(status_code=422, detail=f"{field.label} must be at least {config['min']}.")
            if "max" in config and value > config["max"]:
                raise HTTPException(status_code=422, detail=f"{field.label} must be no more than {config['max']}.")
        elif field.field_type == "date":
            if not isinstance(value, str):
                raise HTTPException(status_code=422, detail=f"{field.label} must be a valid date.")
            try:
                date.fromisoformat(value)
            except ValueError:
                raise HTTPException(status_code=422, detail=f"{field.label} must use a valid YYYY-MM-DD date.")
        elif field.field_type == "select":
            if not isinstance(value, str):
                raise HTTPException(status_code=422, detail=f"{field.label} has an invalid selection.")
            options = field.options or []
            option_values = {
                str(option.get("value")) if isinstance(option, dict) else str(option)
                for option in options
            }
            if value not in option_values:
                raise HTTPException(status_code=422, detail=f"{field.label} contains an invalid option.")
        elif field.field_type == "multiselect":
            if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
                raise HTTPException(status_code=422, detail=f"{field.label} must contain a list of selections.")
            if len(value) != len(set(value)):
                raise HTTPException(status_code=422, detail=f"{field.label} contains duplicate selections.")
            options = field.options or []
            option_values = {
                str(option.get("value")) if isinstance(option, dict) else str(option)
                for option in options
            }
            if any(item not in option_values for item in value):
                raise HTTPException(status_code=422, detail=f"{field.label} contains an invalid option.")
        elif field.field_type == "checkbox":
            if not isinstance(value, bool):
                raise HTTPException(status_code=422, detail=f"{field.label} must be checked or unchecked.")
        elif field.field_type == "file":
            # Citizen evidence photos use the separate authenticated attachment
            # endpoint. No trustworthy file metadata is part of this JSON payload.
            raise HTTPException(
                status_code=422,
                detail=f"{field.label} file upload is not supported in this form yet. Please use the grievance evidence upload.",
            )
        else:
            raise HTTPException(status_code=503, detail="The active policy contains an unsupported form field.")

    # Persist the trace reference with the existing AI review record; this adds
    # no database migration and does not expose it in citizen-facing responses.
    trace_context = current_trace_context()
    review_data = {
        "observability": trace_context,
        "civic_relevance_status": state.get("civic_relevance_status", ""),
        "civic_relevance_reason": state.get("civic_relevance_reason", ""),
        "civic_matched_domain": state.get("civic_matched_domain", ""),
        "confidence": state.get("confidence"),
        "ai_provider": state.get("ai_provider", ""),
        "ai_fallback_reason": state.get("ai_fallback_reason", ""),
        "extracted_fields": state.get("extracted_fields", {}),
        "missing_fields": state.get("missing_fields", []),
        "category_match_status": state.get("category_match_status", "error"),
        "category_match_details": state.get("category_match_details", {}),
        "policy_flags": state.get("policy_flags", []),
        "security_assessment": state.get("security_assessment", {}),
        "human_review_reason": state.get("human_review_reason", ""),
        "is_multi_department": state.get("is_multi_department"),
        "multi_department_detection_status": state.get("multi_department_detection_status", "unavailable"),
        "multi_department_detection_error": state.get("multi_department_detection_error", ""),
        "multi_department_impacts": state.get("multi_department_impacts", []),
        "multi_department_suggested_dependencies": state.get("multi_department_suggested_dependencies", []),
        "multi_department_ai_provider": state.get("multi_department_ai_provider", ""),
        "auto_resolution_allowed": bool(state.get("auto_resolution_allowed", False)),
        "policy_decision": state.get("policy_decision", "HUMAN_REVIEW"),
        "policy_version": state.get("policy_version", "unavailable"),
        "policy_version_id": policy_version_id,
        "confidence_threshold": 0.55,
        "similar_grievances": state.get("similar_grievances", [])[:5],
        "historical_evidence_summary": state.get("historical_evidence_summary", ""),
        "historical_retrieval_status": state.get("historical_retrieval_status", "unavailable"),
        "historical_embedding_model": state.get("historical_embedding_model", ""),
        "errors": state.get("errors", []),
        "audit_actions": state.get("audit_actions", []),
    }
    submitted_at = datetime.now(timezone.utc)
    sla_days_snapshot = int(state.get("sla_days")) if category and state.get("sla_days") else (int(category.sla_days) if category else None)
    new_grievance = Grievance(
        citizen_id=current_user.id,
        title=grievance_data.title.strip(),
        description=grievance_data.description.strip(),
        category_code=category_code,
        policy_version_id=policy_version_id,
        custom_form_data=custom_form_data,
        location=grievance_data.location.strip(),
        latitude=grievance_data.latitude,
        longitude=grievance_data.longitude,
        priority=grievance_data.urgency or (category.default_priority if category else "medium"),
        created_at=submitted_at,
        sla_days_snapshot=sla_days_snapshot,
        sla_due_at=(submitted_at + timedelta(days=sla_days_snapshot)) if sla_days_snapshot else None,
        department_id=(state.get("recommended_department_id") or category.responsible_department_id) if category and not requires_review else None,
        is_sensitive=bool(state.get("is_sensitive", False)),
        requires_human_review=requires_review,
        identity_hiding=bool(state.get("identity_hiding", False)),
        ai_review_data=review_data,
        status="pending_review" if requires_review else "submitted",
    )

    try:
        db.add(new_grievance)
        db.flush()
        incident_result = {"status": "skipped", "reason": "human_review_required"}
        if not requires_review:
            logger.info(
                "Incident clustering started for grievance_id=%s category_code=%s gps_present=%s",
                new_grievance.id,
                new_grievance.category_code,
                new_grievance.latitude is not None and new_grievance.longitude is not None,
            )
            with observe_step(
                "Incident Detection and Grouping",
                input_data={"grievance_id": new_grievance.id, "category_code": new_grievance.category_code},
                metadata={"component": "duplicate_and_incident_clustering"},
                as_type="tool",
            ) as grouping_observation:
                try:
                    # Isolate clustering writes so a clustering-only database failure
                    # cannot roll back an otherwise valid citizen grievance.
                    with db.begin_nested():
                        incident_result = cluster_grievance(db, new_grievance)
                except Exception as exc:
                    cause = exc.__cause__ or exc.__context__
                    logger.exception(
                        "Incident clustering failed for grievance_id=%s error_type=%s cause_type=%s; grievance submission will continue.",
                        new_grievance.id,
                        type(exc).__name__,
                        type(cause).__name__ if cause else None,
                    )
                    incident_result = {
                        "status": "error",
                        "reason": "clustering_internal_error",
                        "error_type": type(exc).__name__,
                        "cause_type": type(cause).__name__ if cause else None,
                    }
                safe_update(grouping_observation, output={
                    "status": incident_result.get("status"),
                    "incident_id": incident_result.get("incident_id"),
                    "reason": incident_result.get("reason"),
                    "error_type": incident_result.get("error_type"),
                    "cause_type": incident_result.get("cause_type"),
                })
            if incident_result.get("status") == "skipped":
                logger.warning(
                    "Incident clustering skipped for grievance_id=%s reason=%s",
                    new_grievance.id,
                    incident_result.get("reason", "unspecified"),
                )
            else:
                logger.info(
                    "Incident clustering finished for grievance_id=%s status=%s incident_id=%s",
                    new_grievance.id,
                    incident_result.get("status"),
                    incident_result.get("incident_id"),
                )
        # Assign a fresh JSON object after flush so SQLAlchemy detects and persists
        # the clustering audit field instead of missing an in-place dict mutation.
        review_data["incident_clustering"] = incident_result
        new_grievance.ai_review_data = {**review_data}
        flag_modified(new_grievance, "ai_review_data")
        if requires_review:
            triage = score_human_review_item(
                new_grievance,
                category=category,
                now=datetime.now(timezone.utc),
            )
            if triage["triage_band"] == "P0":
                review_title = "P0 critical grievance requires immediate review"
            elif triage["triage_band"] == "P1":
                review_title = "P1 urgent grievance requires same-day review"
            else:
                review_title = "Grievance requires human review"
            reasons = "; ".join(triage.get("priority_reasons", [])[:3])
            handling = (
                " Protected/identity-safe handling is required."
                if triage.get("sensitivity_level") == "protected"
                else ""
            )
            review_message = (
                f"Grievance #{new_grievance.id} is waiting in the Human Review Centre. "
                f"Triage: {triage['triage_band']} ({triage['triage_score']}/100). "
                f"{reasons}{handling}"
            )[:1000]
            admins = db.query(SystemAdmin.user_id).all()
            for (admin_user_id,) in admins:
                db.add(Notification(
                    user_id=admin_user_id,
                    grievance_id=new_grievance.id,
                    type="review",
                    title=review_title,
                    message=review_message,
                ))
        else:
            admins = db.query(DepartmentAdmin.user_id).filter(
                DepartmentAdmin.department_id == category.responsible_department_id
            ).all()
            for (admin_user_id,) in admins:
                db.add(Notification(
                    user_id=admin_user_id, grievance_id=new_grievance.id,
                    type="assignment", title="New grievance received",
                    message=f"A new grievance #{new_grievance.id} was automatically categorized and sent to your department queue.",
                ))

        # A successful grouping event is fanned out to every linked grievance.
        # Each owner/supporter receives a notification carrying their own
        # grievance_id. Failures in this secondary fan-out must not roll back
        # the citizen's already-valid grievance submission.
        if incident_result.get("status") in {"created", "linked"} and incident_result.get("incident_id"):
            incident = db.query(Incident).filter(
                Incident.id == incident_result["incident_id"]
            ).first()
            if incident:
                try:
                    with db.begin_nested():
                        fanout = notify_incident_citizens(
                            db=db,
                            incident_id=incident.id,
                            notification_type="status",
                            title="Related incident update",
                            message=(
                                f"Your report is now tracked under incident {incident.incident_code}. "
                                "Your individual grievance reference and status remain unchanged."
                                if incident_result["status"] == "created"
                                else (
                                    f"A related report was added to incident {incident.incident_code}. "
                                    "Your individual grievance reference and status remain unchanged."
                                )
                            ),
                        )
                    logger.info(
                        "Incident notification fanout completed incident_id=%s grievances=%s notifications=%s",
                        incident.id,
                        fanout["grievance_count"],
                        fanout["notification_count"],
                    )
                except Exception:
                    logger.exception(
                        "Incident notification fanout failed for grievance_id=%s; preserving grievance.",
                        new_grievance.id,
                    )
                    db.add(Notification(
                        user_id=current_user.id,
                        grievance_id=new_grievance.id,
                        type="status",
                        title="Grievance received",
                        message=(
                            f"Grievance #{new_grievance.id} has been recorded. "
                            "Incident-group notifications are temporarily unavailable; "
                            "your grievance remains individually trackable."
                        ),
                    ))
            else:
                db.add(Notification(
                    user_id=current_user.id,
                    grievance_id=new_grievance.id,
                    type="status",
                    title="Grievance received",
                    message=f"Grievance #{new_grievance.id} has been recorded and remains individually trackable.",
                ))
        else:
            reason = incident_result.get("reason", "matching_unavailable")
            if reason == "human_review_required":
                citizen_message = (
                    f"Grievance #{new_grievance.id} has been recorded and is waiting for System Admin review. "
                    "Incident grouping can be assessed after review."
                )
            elif reason in {"missing_or_invalid_coordinates", "missing_or_insufficient_address"}:
                citizen_message = (
                    f"Grievance #{new_grievance.id} has been recorded. Automatic incident grouping "
                    "needs either valid GPS coordinates or a specific locality/address such as an "
                    "area and nearby street or landmark. Your grievance remains individually trackable."
                )
            elif reason in {"embedding_unavailable", "candidate_embedding_unavailable", "candidate_embedding_invalid"}:
                citizen_message = (
                    f"Grievance #{new_grievance.id} has been recorded. Semantic incident matching "
                    "is temporarily unavailable, so this report has been kept as an independent grievance."
                )
            elif incident_result.get("status") == "error":
                citizen_message = (
                    f"Grievance #{new_grievance.id} has been recorded, but automatic incident grouping "
                    "could not complete. Your grievance has not been discarded and remains individually trackable."
                )
            else:
                citizen_message = (
                    f"Grievance #{new_grievance.id} has been recorded. It remains individually trackable; "
                    "automatic incident grouping was not applied."
                )
            db.add(Notification(
                user_id=current_user.id,
                grievance_id=new_grievance.id,
                type="status",
                title="Grievance received",
                message=citizen_message,
            ))

        with observe_step(
            "Grievance Submission Notification Event",
            input_data={"grievance_id": new_grievance.id},
            metadata={"channel": "automation_outbox", "event": "grievance_submitted"},
            as_type="tool",
        ) as notification_observation:
            email_event = queue_grievance_submission_email_event(
                db=db,
                grievance=new_grievance,
                citizen=current_user,
                category=category,
            )
            safe_update(notification_observation, output={
                "queued": email_event is not None,
                "event_type": getattr(email_event, "event_type", None),
            })
        db.commit()
        db.refresh(new_grievance)
        if email_event is not None and background_tasks is not None:
            background_tasks.add_task(dispatch_automation_event, email_event.event_id)
        return new_grievance
    except Exception as exc:
        db.rollback()
        print("GRIEVANCE DATABASE ERROR:", repr(exc))
        raise HTTPException(status_code=500, detail="Failed to submit grievance.") from exc


@router.get("/{grievance_id}/trace")
def get_grievance_observability_trace(
    grievance_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Return a trace URL only to staff already authorized to view this grievance."""
    if current_user.role not in {"system_admin", "department_admin", "officer"}:
        raise HTTPException(status_code=403, detail="Staff access is required to view AI traces.")

    grievance = get_visible_grievances(db, current_user).filter(
        Grievance.id == grievance_id
    ).first()
    if not grievance:
        raise HTTPException(status_code=404, detail="Grievance not found.")

    trace = ((grievance.ai_review_data or {}).get("observability") or {})
    trace_id = trace.get("trace_id")
    trace_url = trace.get("trace_url")
    if not trace_id or not trace_url:
        return {"available": False, "message": "No Langfuse trace is available for this grievance."}

    return {
        "available": True,
        "grievance_id": grievance.id,
        "trace_id": trace_id,
        "trace_url": trace_url,
        "visibility": "restricted_to_authorized_langfuse_project_members",
    }


@router.get("/", response_model=list[GrievanceResponse])
def get_grievances(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return get_visible_grievances(db, current_user).order_by(Grievance.created_at.desc()).all()


@router.get("/{grievance_id}", response_model=GrievanceResponse)
def get_grievance(grievance_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    grievance = get_visible_grievances(db, current_user).filter(Grievance.id == grievance_id).first()
    if not grievance:
        raise HTTPException(status_code=404, detail="Grievance not found.")
    return grievance



class NaturalIntakeRequest(BaseModel):
    complaint: str = Field(min_length=10, max_length=10000)


def _citizen_can_access_review_request(db: Session, grievance: Grievance, current_user: User) -> bool:
    if current_user.role != "citizen":
        return False
    if grievance.citizen_id == current_user.id:
        return True
    return db.query(GrievanceSupporter.id).filter(
        GrievanceSupporter.grievance_id == grievance.id,
        GrievanceSupporter.citizen_id == current_user.id,
    ).first() is not None


def _latest_review_information_request(grievance: Grievance):
    history = list(grievance.review_history or [])
    for index in range(len(history) - 1, -1, -1):
        event = history[index]
        if isinstance(event, dict) and event.get("action") == "information_requested":
            return history, index, event
    return history, None, None


@router.get("/{grievance_id}/review-information")
def get_review_information_request(
    grievance_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    grievance = db.query(Grievance).filter(Grievance.id == grievance_id).first()
    if not grievance:
        raise HTTPException(status_code=404, detail="Grievance not found.")
    if not _citizen_can_access_review_request(db, grievance, current_user):
        raise HTTPException(status_code=404, detail="Grievance not found.")

    _, _, event = _latest_review_information_request(grievance)
    if not event:
        return {"requested": False, "pending": False}

    metadata = event.get("metadata") if isinstance(event.get("metadata"), dict) else {}
    response = metadata.get("response")
    return {
        "requested": True,
        "pending": not bool(response),
        "request_note": metadata.get("request_note"),
        "requested_at": metadata.get("requested_at") or event.get("occurred_at"),
        "response": response,
        "require_photo": bool(metadata.get("require_photo")),
        "response_attachment_id": metadata.get("response_attachment_id"),
        "responded_at": metadata.get("responded_at"),
    }


@router.post("/{grievance_id}/review-response")
def submit_review_information_response(
    grievance_id: int,
    payload: GrievanceReviewResponseRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    grievance = db.query(Grievance).filter(Grievance.id == grievance_id).with_for_update().first()
    if not grievance:
        raise HTTPException(status_code=404, detail="Grievance not found.")
    if not _citizen_can_access_review_request(db, grievance, current_user):
        raise HTTPException(status_code=404, detail="Grievance not found.")
    if grievance.status != "pending_review":
        raise HTTPException(status_code=409, detail="This grievance is no longer waiting for human review.")

    history, request_index, request_event = _latest_review_information_request(grievance)
    if request_event is None:
        raise HTTPException(status_code=409, detail="There is no open request for additional information.")
    metadata = request_event.get("metadata") if isinstance(request_event.get("metadata"), dict) else {}
    if metadata.get("response"):
        raise HTTPException(status_code=409, detail="A response has already been submitted for this request.")

    response_text = payload.response.strip()
    if len(response_text) < 10:
        raise HTTPException(status_code=422, detail="Please provide at least 10 characters of useful information.")
    response_attachment = None
    if metadata.get("require_photo"):
        if not payload.photo_attachment_id:
            raise HTTPException(status_code=422, detail="This request requires a photo from the citizen.")
        response_attachment = db.query(GrievanceAttachment).filter(
            GrievanceAttachment.id == payload.photo_attachment_id,
            GrievanceAttachment.grievance_id == grievance.id,
            GrievanceAttachment.uploaded_by_user_id == current_user.id,
        ).first()
        if not response_attachment:
            raise HTTPException(status_code=403, detail="The photo must be uploaded by you for this grievance.")
        requested_at = metadata.get("requested_at") or request_event.get("occurred_at")
        if requested_at and response_attachment.uploaded_at:
            requested_dt = datetime.fromisoformat(requested_at.replace("Z", "+00:00"))
            uploaded_dt = response_attachment.uploaded_at
            if uploaded_dt.tzinfo is None:
                uploaded_dt = uploaded_dt.replace(tzinfo=timezone.utc)
            if uploaded_dt < requested_dt:
                raise HTTPException(status_code=422, detail="Please upload a new photo after the admin's request.")
    now = datetime.now(timezone.utc)
    updated_event = dict(request_event)
    updated_metadata = dict(metadata)
    updated_metadata.update({
        "response": response_text,
        "responded_at": now.isoformat(),
        "responded_by_user_id": current_user.id,
        "response_attachment_id": response_attachment.id if response_attachment else None,
        "response_attachment_name": response_attachment.file_name if response_attachment else None,
    })
    updated_event["metadata"] = updated_metadata
    history[request_index] = updated_event
    history.append({
        "action": "information_responded",
        "actor_user_id": current_user.id,
        "actor_name": current_user.full_name,
        "occurred_at": now.isoformat(),
        "metadata": {"response_length": len(response_text)},
    })
    grievance.review_history = history[-100:]
    grievance.review_stage = "claimed" if grievance.review_assigned_to_user_id else "queued"

    recipients = set()
    if grievance.review_assigned_to_user_id:
        recipients.add(grievance.review_assigned_to_user_id)
    else:
        recipients.update(
            user_id for (user_id,) in db.query(SystemAdmin.user_id).all()
        )
    for recipient_id in recipients:
        db.add(Notification(
            user_id=recipient_id,
            grievance_id=grievance.id,
            type="review",
            title="Citizen responded to your information request",
            message=f"The citizen submitted additional information for grievance #{grievance.id}. Reopen the Human Review Centre to continue the review.",
        ))

    db.commit()
    return {
        "success": True,
        "message": "Your additional information has been sent to the review team.",
        "review_stage": grievance.review_stage,
        "responded_at": now.isoformat(),
    }


@router.post("/intake/draft")
def create_natural_intake_draft(
    data: NaturalIntakeRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Convert a citizen's free-form multilingual complaint into an editable draft.

    This endpoint never creates a grievance. The citizen must review the
    returned fields and explicitly submit through the existing POST / endpoint.
    """
    if current_user.role != "citizen":
        raise HTTPException(status_code=403, detail="Only citizens can create an intake draft.")

    complaint = data.complaint.strip()
    state = {
        "citizen_id": current_user.id,
        "title": "",
        "description": complaint,
        "location": "",
        "errors": [],
        "audit_actions": [],
    }

    # Run the relevance gate before retrieval or extraction. Personal/private
    # issues and unclear reports are not converted into grievance drafts.
    state = _check_civic_relevance(state, db)
    if state.get("civic_relevance_status") != "in_scope":
        return {
            "relevance_status": state.get("civic_relevance_status", "uncertain"),
            "relevance_reason": state.get("civic_relevance_reason", ""),
            "matched_domain": state.get("civic_matched_domain", "none"),
            "is_civic_grievance": False,
            "can_submit": False,
            "title": "",
            "description": complaint,
            "original_complaint": complaint,
            "location": "",
            "category_code": None,
            "category": None,
            "urgency": "medium",
            "confidence": 0.0,
            "missing_details": [],
            "provider": state.get("civic_relevance_provider"),
            "category_match_status": "not_checked",
            "requires_human_review": False,
        }

    # Retrieve precedents before intake so the agent can consider them as
    # context, while the prompt explicitly forbids treating them as decisions.
    state = historical_retriever(state, db=db)
    state = intake_agent(state)
    category = None
    category_code = state.get("category_code")
    if category_code:
        category = db.query(GrievanceCategory).filter(
            GrievanceCategory.category_code == category_code
        ).first()

    text = complaint.lower()
    critical_terms = (
        "life threatening", "life-threatening", "fire", "gas leak", "live wire",
        "electric shock", "major accident", "आग लागली", "गॅस गळती",
        "वीज प्रवाह", "करंट लागला", "जीवाला धोका", "जीवघेणा",
        "आग", "करंट", "आपत्कालीन",
    )
    urgent_terms = (
        "urgent", "emergency", "immediately", "danger", "unsafe",
        "तातडी", "तात्काळ", "धोका", "अपघात", "विषारी", "धमकी",
        "खूप गंभीर", "जल्दी", "तुरंत", "खतरा", "गंभीर",
    )
    fallback_urgency = (
        "critical" if any(term in text for term in critical_terms)
        else "high" if any(term in text for term in urgent_terms)
        else "medium"
    )
    urgency = state.get("urgency") or fallback_urgency

    extracted = state.get("extracted_fields") or {}
    title = (extracted.get("issue") or "").strip()
    location = (extracted.get("location") or "").strip()
    missing_details = list(state.get("missing_fields") or [])
    if not location and "location" not in [item.lower() for item in missing_details]:
        missing_details.append("Exact location (area, street or landmark)")
    if not title:
        title = complaint[:120].strip()
        if "Clear issue summary" not in missing_details:
            missing_details.append("Clear issue summary")

    return {
        "relevance_status": state.get("civic_relevance_status", "in_scope"),
        "relevance_reason": state.get("civic_relevance_reason", ""),
        "matched_domain": state.get("civic_matched_domain", ""),
        "is_civic_grievance": True,
        "can_submit": True,
        "title": title[:200],
        "description": (extracted.get("description") or complaint).strip()[:10000],
        "original_complaint": complaint,
        "location": location[:255],
        "category_code": category.category_code if category else None,
        "category": (
            f"{category.category} — {category.subcategory}" if category else None
        ),
        "urgency": urgency,
        "confidence": state.get("confidence", 0.0),
        "missing_details": missing_details,
        "provider": state.get("ai_provider"),
        "category_match_status": state.get("category_match_status", "unmatched"),
        "requires_human_review": bool(
            state.get("requires_human_review")
            or state.get("errors")
            or not category
        ),
    }
