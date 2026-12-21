import math
import os

from fastapi import APIRouter, Depends, HTTPException
from google import genai
from sqlalchemy.orm import Session
from sqlalchemy import or_
from rapidfuzz import fuzz

from app.ai.pipeline import grievance_pipeline
from app.ai.nodes.policy import policy_agent
from app.database import get_db
from app.dependencies import get_current_user
from app.models.grievance import Grievance
from app.models.user import User
from app.models.role_profiles import DepartmentAdmin, Officer, SystemAdmin
from app.models.grievance_category import GrievanceCategory
from app.models.workflow import GrievanceSupporter, Notification
from app.schemas.grievance import GrievanceCreate, GrievanceResponse


router = APIRouter(prefix="/api/grievances", tags=["Grievances"])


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


def _semantic_similarity_scores(title: str, description: str, location: str, grievances: list[Grievance]) -> tuple[dict[int, int], str]:
    """Compare multilingual complaint meaning with Gemini embeddings; safely fall back to lexical matching."""
    incoming = f"{title} {description}".strip()[:1800]
    texts = [f"{item.title} {item.description}".strip()[:1800] for item in grievances]
    location_text = (location or "").strip().lower()
    api_key = os.getenv("GEMINI_API_KEY")
    if api_key and grievances:
        try:
            client = genai.Client(api_key=api_key)
            response = client.models.embed_content(
                model=os.getenv("GEMINI_EMBEDDING_MODEL", "gemini-embedding-001"),
                contents=[incoming, *texts],
            )
            vectors = [item.values for item in response.embeddings]
            base = vectors[0]
            base_norm = math.sqrt(sum(value * value for value in base)) or 1.0
            scores = {}
            for item, vector in zip(grievances, vectors[1:]):
                norm = math.sqrt(sum(value * value for value in vector)) or 1.0
                cosine = sum(a * b for a, b in zip(base, vector)) / (base_norm * norm)
                semantic = max(0.0, min(1.0, cosine))
                location_score = fuzz.token_set_ratio(location_text, (item.location or "").lower()) / 100
                scores[item.id] = round((semantic * 0.80 + location_score * 0.20) * 100)
            return scores, "multilingual_semantic"
        except Exception as exc:
            print("MULTILINGUAL EMBEDDING FALLBACK:", repr(exc))

    scores = {}
    for item in grievances:
        incoming_text = f"{title} {description}".strip().lower()
        existing_text = f"{item.title} {item.description}".strip().lower()
        text_score = fuzz.token_set_ratio(incoming_text, existing_text)
        location_score = fuzz.token_set_ratio(location_text, (item.location or "").lower())
        scores[item.id] = round(text_score * 0.75 + location_score * 0.25)
    return scores, "lexical_fallback"


@router.post("/classify")
def classify_grievance(data: GrievanceCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Return a multilingual AI category suggestion without creating a grievance."""
    if current_user.role != "citizen":
        raise HTTPException(status_code=403, detail="Only citizens can classify a grievance.")
    state = {
        "citizen_id": current_user.id,
        "title": data.title.strip(),
        "description": data.description.strip(),
        "location": data.location.strip(),
        "errors": [],
        "audit_actions": [],
    }
    try:
        state = grievance_pipeline(state)
    except Exception as exc:
        state.setdefault("errors", []).append(f"AI pipeline error: {exc}")
        state["requires_human_review"] = True
        state["category_match_status"] = "error"

    code = state.get("category_code")
    category = db.query(GrievanceCategory).filter(
        GrievanceCategory.category_code == code
    ).first() if code else None
    return {
        "suggested_category": ({
            "category_code": category.category_code,
            "category": category.category,
            "subcategory": category.subcategory,
            "department_id": category.responsible_department_id,
            "department_name": category.responsible_department,
        } if category else None),
        "confidence": state.get("confidence", 0),
        "category_match_status": state.get("category_match_status", "error"),
        "requires_human_review": bool(state.get("requires_human_review", True)),
        "human_review_reason": state.get("human_review_reason", ""),
        "errors": state.get("errors", []),
    }


@router.post("/similar")
def find_similar_grievances(data: GrievanceCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    if current_user.role != "citizen":
        raise HTTPException(status_code=403, detail="Only citizens can search for similar grievances.")
    candidates = db.query(Grievance).filter(
        Grievance.status.notin_(["pending_review", "resolved"]),
        Grievance.is_sensitive.is_(False), Grievance.identity_hiding.is_(False),
    ).order_by(Grievance.created_at.desc()).limit(80).all()
    candidates = [item for item in candidates if item.citizen_id != current_user.id]
    scores, matching_mode = _semantic_similarity_scores(data.title, data.description, data.location, candidates)
    matches = []
    for item in candidates:
        score = scores.get(item.id, 0)
        if score >= 68:
            count = db.query(GrievanceSupporter.id).filter(GrievanceSupporter.grievance_id == item.id).count()
            matches.append({"id": item.id, "title": item.title, "description": item.description[:500], "location": item.location, "status": item.status, "created_at": item.created_at, "similarity_score": score, "supporter_count": count + 1})
    matches.sort(key=lambda row: row["similarity_score"], reverse=True)
    return {"matches": matches[:5], "matching_mode": matching_mode}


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
    support_scores, _ = _semantic_similarity_scores(data.title, data.description, data.location, [grievance])
    if support_scores.get(grievance.id, 0) < 68:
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
def create_grievance(
    grievance_data: GrievanceCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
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
    try:
        state = grievance_pipeline(state)
    except Exception as exc:
        state.setdefault("errors", []).append(f"AI pipeline error: {exc}")
        state["requires_human_review"] = True
        state["category_match_status"] = "error"

    category = None
    category_code = state.get("category_code")
    if grievance_data.confirmed_category_code:
        confirmed = db.query(GrievanceCategory).filter(
            GrievanceCategory.category_code == grievance_data.confirmed_category_code.strip().upper()
        ).first()
        if not confirmed:
            raise HTTPException(status_code=422, detail="The selected category is not in the official category master.")
        # Citizen confirmation selects the official category, but policy is rerun
        # against the original complaint and can still require System Admin review.
        state["category_code"] = confirmed.category_code
        state["category_match_status"] = "matched"
        state["category_match_details"] = {
            **(state.get("category_match_details") or {}),
            "citizen_confirmed": True,
            "confirmed_category_code": confirmed.category_code,
        }
        state = policy_agent(state)
        # Intake/model errors no longer invalidate a citizen-confirmed official code;
        # policy-agent errors remain fail-safe and continue to require review.
        state["errors"] = [error for error in state.get("errors", []) if "Policy Agent error" in str(error)]
        category_code = confirmed.category_code
    if category_code:
        category = db.query(GrievanceCategory).filter(
            GrievanceCategory.category_code == category_code
        ).first()

    requires_review = bool(
        state.get("requires_human_review") or state.get("errors")
        or not category or state.get("category_match_status") != "matched"
    )
    if not category:
        category_code = None

    review_data = {
        "confidence": state.get("confidence"),
        "extracted_fields": state.get("extracted_fields", {}),
        "missing_fields": state.get("missing_fields", []),
        "category_match_status": state.get("category_match_status", "error"),
        "category_match_details": state.get("category_match_details", {}),
        "policy_flags": state.get("policy_flags", []),
        "human_review_reason": state.get("human_review_reason", ""),
        "auto_resolution_allowed": bool(state.get("auto_resolution_allowed", False)),
        "errors": state.get("errors", []),
        "audit_actions": state.get("audit_actions", []),
    }
    new_grievance = Grievance(
        citizen_id=current_user.id,
        title=grievance_data.title.strip(),
        description=grievance_data.description.strip(),
        category_code=category_code,
        location=grievance_data.location.strip(),
        priority=category.default_priority if category else "medium",
        department_id=category.responsible_department_id if category and not requires_review else None,
        is_sensitive=bool(state.get("is_sensitive", False)),
        requires_human_review=requires_review,
        identity_hiding=bool(state.get("identity_hiding", False)),
        ai_review_data=review_data,
        status="pending_review" if requires_review else "submitted",
    )

    try:
        db.add(new_grievance)
        db.flush()
        if requires_review:
            admins = db.query(SystemAdmin.user_id).all()
            for (admin_user_id,) in admins:
                db.add(Notification(
                    user_id=admin_user_id, grievance_id=new_grievance.id,
                    type="review", title="Grievance requires human review",
                    message=f"Grievance #{new_grievance.id} is waiting in the Human Review Centre.",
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
        db.commit()
        db.refresh(new_grievance)
        return new_grievance
    except Exception as exc:
        db.rollback()
        print("GRIEVANCE DATABASE ERROR:", repr(exc))
        raise HTTPException(status_code=500, detail="Failed to submit grievance.") from exc


@router.get("/", response_model=list[GrievanceResponse])
def get_grievances(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return get_visible_grievances(db, current_user).order_by(Grievance.created_at.desc()).all()


@router.get("/{grievance_id}", response_model=GrievanceResponse)
def get_grievance(grievance_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    grievance = get_visible_grievances(db, current_user).filter(Grievance.id == grievance_id).first()
    if not grievance:
        raise HTTPException(status_code=404, detail="Grievance not found.")
    return grievance
