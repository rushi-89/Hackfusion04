import hashlib
import os
import secrets
from datetime import datetime, timedelta, timezone

import httpx
from urllib.parse import urlencode, urlsplit, urlunsplit

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.models.department import Department
from app.models.role_profiles import (
    Citizen,
    DepartmentAdmin,
    Officer,
    SystemAdmin,
)
from app.models.user import User
from app.models.user_security import MFARecoveryCode, StaffInvitation, UserMFA
from app.models.grievance import Grievance
from app.models.grievance_category import GrievanceCategory
from app.models.workflow import Notification
from app.services.automation_outbox import dispatch_automation_event, queue_automation_event
from app.services.grievance_email_events import queue_grievance_status_email_event
from app.services.incident_clustering import cluster_grievance
from app.services.human_review_triage import score_human_review_item


router = APIRouter(prefix="/api/admin", tags=["System Administration"])


class CreateStaffRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=100)
    email: EmailStr
    role: str
    department_id: int = Field(gt=0)


class BulkCreateStaffRequest(BaseModel):
    staff: list[CreateStaffRequest] = Field(min_length=1, max_length=100)


def require_system_admin(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> User:
    if current_user.role != "system_admin":
        raise HTTPException(
            status_code=403,
            detail="Only system administrators can manage staff accounts.",
        )

    profile = db.query(SystemAdmin).filter(
        SystemAdmin.user_id == current_user.id
    ).first()
    if not profile:
        raise HTTPException(
            status_code=403,
            detail="System administrator profile is missing.",
        )

    return current_user


def _build_invitation_url(raw_token: str) -> str:
    """Build an HTTPS frontend URL with the bearer token in its URL fragment.

    URL fragments are not sent in HTTP requests or Referer headers. The frontend
    reads the fragment and removes it from browser history before submitting it.
    """
    base_url = os.getenv("STAFF_INVITATION_BASE_URL", "").strip()
    if not base_url:
        raise RuntimeError("STAFF_INVITATION_BASE_URL is not configured.")

    parsed = urlsplit(base_url)
    if parsed.scheme != "https" or not parsed.netloc:
        raise RuntimeError(
            "STAFF_INVITATION_BASE_URL must be an absolute HTTPS frontend URL."
        )

    # Ensure any existing fragment is discarded before adding the one-time token.
    clean_base = urlunsplit(
        (parsed.scheme, parsed.netloc, parsed.path, parsed.query, "")
    )
    return f"{clean_base}#{urlencode({'token': raw_token})}"


@router.get("/users")
def list_users(
    db: Session = Depends(get_db),
    system_admin: User = Depends(require_system_admin),
):
    """Return account directory data without passwords, MFA secrets or invite tokens."""
    users = db.query(User).order_by(User.created_at.desc()).all()
    result = []

    for user in users:
        department_id = user.department_id

        if user.role == "department_admin":
            profile = db.query(DepartmentAdmin).filter(
                DepartmentAdmin.user_id == user.id
            ).first()
            department_id = profile.department_id if profile else department_id
        elif user.role == "officer":
            profile = db.query(Officer).filter(
                Officer.user_id == user.id
            ).first()
            department_id = profile.department_id if profile else department_id

        department = None
        if department_id:
            department = db.query(Department).filter(
                Department.id == department_id
            ).first()

        mfa = db.query(UserMFA).filter(
            UserMFA.user_id == user.id
        ).first()

        result.append({
            "id": user.id,
            "full_name": user.full_name,
            "email": user.email,
            "role": user.role,
            "department_id": department_id,
            "department_name": department.name if department else None,
            "is_active": user.is_active,
            "mfa_enabled": bool(mfa and mfa.is_enabled),
            "created_at": user.created_at,
        })

    return result


def _create_staff_invitation(
    payload: CreateStaffRequest,
    db: Session,
    system_admin: User,
    background_tasks: BackgroundTasks | None = None,
):
    """Create a pending staff account and a one-time activation link."""
    if payload.role not in {"department_admin", "officer"}:
        raise HTTPException(
            status_code=400,
            detail="Only department_admin and officer accounts can be invited here.",
        )

    department = db.query(Department).filter(
        Department.id == payload.department_id,
        Department.is_active.is_(True),
    ).first()
    if not department:
        raise HTTPException(status_code=404, detail="Active department not found.")

    email = str(payload.email).lower().strip()
    full_name = payload.full_name.strip()
    now = datetime.now(timezone.utc)

    try:
        existing_user = db.query(User).filter(
            User.email == email
        ).with_for_update().first()

        if payload.role == "officer":
            if existing_user and (
                existing_user.is_active
                or existing_user.role != "officer"
                or existing_user.hashed_password
                or existing_user.google_sub
            ):
                raise HTTPException(
                    status_code=409,
                    detail="This email already belongs to an active or previously activated account.",
                )

            if existing_user:
                officer_user = existing_user
                officer_user.full_name = full_name
                officer_user.department_id = department.id
            else:
                officer_user = User(
                    full_name=full_name,
                    email=email,
                    role="officer",
                    department_id=department.id,
                    hashed_password=None,
                    google_sub=None,
                    is_active=False,
                )
                db.add(officer_user)
                db.flush()

            officer_profile = db.query(Officer).filter(
                Officer.user_id == officer_user.id
            ).first()
            if officer_profile and (
                not officer_profile.activation_pending
                or officer_profile.department_id != department.id
                or officer_profile.availability_status != "available"
            ):
                raise HTTPException(
                    status_code=409,
                    detail="This officer is already registered or belongs to another department.",
                )
            if officer_profile is None:
                db.add(Officer(
                    user_id=officer_user.id,
                    department_id=department.id,
                    availability_status="available",
                    activation_pending=True,
                    created_by_user_id=system_admin.id,
                ))
            else:
                officer_profile.activation_pending = True
                officer_profile.availability_status = "available"
            legacy_user_id = officer_user.id
        else:
            legacy_user_id = None
            if existing_user:
                if existing_user.is_active or existing_user.role != payload.role:
                    raise HTTPException(
                        status_code=409,
                        detail="This email already belongs to an active account or a different role.",
                    )
                legacy_user_id = existing_user.id

        # Revoke all previous unused links before issuing the new one.
        db.query(StaffInvitation).filter(
            StaffInvitation.email == email,
            StaffInvitation.accepted_at.is_(None),
            StaffInvitation.revoked_at.is_(None),
        ).update({"revoked_at": now}, synchronize_session=False)

        raw_token = secrets.token_urlsafe(32)
        expires_at = now + timedelta(hours=24)
        invitation_url = _build_invitation_url(raw_token)
        db.add(StaffInvitation(
            user_id=legacy_user_id,
            email=email,
            full_name=full_name,
            role=payload.role,
            department_id=department.id,
            token_hash=hashlib.sha256(raw_token.encode("utf-8")).hexdigest(),
            expires_at=expires_at,
            created_by_user_id=system_admin.id,
        ))

        email_status = "not_applicable"
        event_id = None
        if payload.role == "officer":
            # Queue the email in the same transaction, but isolate queue errors
            # so the admin still receives a valid activation link to share.
            try:
                with db.begin_nested():
                    event = queue_automation_event(
                        db,
                        event_type="staff.officer_invited",
                        data={
                            "recipient": {"name": full_name, "email": email},
                            "department": {"id": department.id, "name": department.name},
                            "activation": {
                                "required": True,
                                "url": invitation_url,
                                "expires_at": expires_at.isoformat(),
                            },
                            "dashboard_url": os.getenv("FRONTEND_ORIGINS", "").split(",")[0].strip().rstrip("/"),
                        },
                    )
                    event_id = event.event_id
                email_status = "queued"
            except Exception:
                email_status = "not_queued"
                # The activation link remains valid and is returned to the admin.
                import logging
                logging.getLogger(__name__).exception(
                    "Could not queue officer invitation email for %s", email
                )

        db.commit()

        if event_id and background_tasks is not None:
            background_tasks.add_task(dispatch_automation_event, event_id)

        user_id = legacy_user_id
        return {
            "message": (
                "Officer registered and activation link generated. Email notification queued; delivery is not yet confirmed."
                if payload.role == "officer" and email_status == "queued"
                else "Officer registered and activation link generated. Email could not be queued; copy and share the link below."
                if payload.role == "officer"
                else "Invitation generated. The staff account will be created after the recipient sets a password and activates the link."
            ),
            "invitation_url": invitation_url,
            "expires_at": expires_at,
            "email_status": email_status,
            "user": {
                "id": user_id,
                "full_name": full_name,
                "email": email,
                "role": payload.role,
                "department_id": department.id,
                "is_active": False,
            },
        }
    except HTTPException:
        db.rollback()
        raise
    except RuntimeError as exc:
        db.rollback()
        raise HTTPException(status_code=503, detail=str(exc))
    except Exception:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Unable to create the staff invitation.",
        )

@router.post("/users", status_code=201)
def invite_staff_user(
    payload: CreateStaffRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    system_admin: User = Depends(require_system_admin),
):
    return _create_staff_invitation(payload, db, system_admin, background_tasks)


@router.post("/users/bulk", status_code=201)
def invite_staff_users_bulk(
    payload: BulkCreateStaffRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    system_admin: User = Depends(require_system_admin),
):
    """Create staff invitations row-by-row; one invalid row does not cancel others."""
    results = []
    seen_emails = set()

    for row_number, staff in enumerate(payload.staff, start=1):
        email = str(staff.email).strip().lower()
        if email in seen_emails:
            results.append({
                "row": row_number,
                "status": "failed",
                "full_name": staff.full_name,
                "email": email,
                "role": staff.role,
                "detail": "This email appears more than once in the uploaded CSV.",
            })
            continue
        seen_emails.add(email)

        try:
            invitation = _create_staff_invitation(staff, db, system_admin, background_tasks)
            invited_user = invitation["user"]
            results.append({
                "row": row_number,
                "status": "created",
                "full_name": invited_user["full_name"],
                "email": invited_user["email"],
                "role": invited_user["role"],
                "department_id": invited_user["department_id"],
                "invitation_url": invitation["invitation_url"],
                "expires_at": invitation["expires_at"],
                "email_status": invitation.get("email_status"),
            })
        except HTTPException as exc:
            db.rollback()
            results.append({
                "row": row_number,
                "status": "failed",
                "full_name": staff.full_name,
                "email": email,
                "role": staff.role,
                "detail": str(exc.detail),
            })
        except Exception:
            db.rollback()
            results.append({
                "row": row_number,
                "status": "failed",
                "full_name": staff.full_name,
                "email": email,
                "role": staff.role,
                "detail": "Unable to create the staff invitation for this row.",
            })

    created_count = sum(item["status"] == "created" for item in results)
    failed_count = len(results) - created_count
    return {
        "message": f"Created {created_count} invitation(s); {failed_count} row(s) failed.",
        "created_count": created_count,
        "failed_count": failed_count,
        "results": results,
    }



class GrievanceReviewRequest(BaseModel):
    action: str
    category_code: str | None = None
    priority: str | None = None
    note: str | None = Field(default=None, max_length=2000)
    priority_override_reason: str | None = Field(default=None, max_length=2000)


class GrievanceInformationRequest(BaseModel):
    note: str = Field(min_length=10, max_length=2000)
    require_photo: bool = False


def _append_review_history(grievance: Grievance, actor: User, action: str, metadata: dict | None = None):
    history = list(grievance.review_history or [])
    history.append({
        "action": action,
        "actor_user_id": actor.id,
        "actor_name": actor.full_name,
        "occurred_at": datetime.now(timezone.utc).isoformat(),
        "metadata": metadata or {},
    })
    # Bound the audit payload while retaining the latest complete review events.
    grievance.review_history = history[-100:]


@router.get("/grievances/review-queue")
def list_grievance_review_queue(
    db: Session = Depends(get_db),
    system_admin: User = Depends(require_system_admin),
):
    """Return a risk-ranked review queue with separate urgency and privacy signals."""
    now = datetime.now(timezone.utc)
    grievances = db.query(Grievance).filter(
        Grievance.status == "pending_review"
    ).all()

    category_codes = {item.category_code for item in grievances if item.category_code}
    categories = db.query(GrievanceCategory).filter(
        GrievanceCategory.category_code.in_(category_codes)
    ).all() if category_codes else []
    category_by_code = {item.category_code: item for item in categories}

    reviewer_ids = {
        item.review_assigned_to_user_id
        for item in grievances
        if item.review_assigned_to_user_id is not None
    }
    reviewers = db.query(User).filter(User.id.in_(reviewer_ids)).all() if reviewer_ids else []
    reviewer_names = {item.id: item.full_name for item in reviewers}

    result = []
    for item in grievances:
        triage = score_human_review_item(
            item,
            category=category_by_code.get(item.category_code),
            now=now,
        )
        result.append({
            "id": item.id,
            "citizen_id": item.citizen_id,
            "title": item.title,
            "description": item.description,
            "location": item.location,
            "category_code": item.category_code,
            "priority": item.priority,
            "is_sensitive": item.is_sensitive,
            "identity_hiding": item.identity_hiding,
            "requires_human_review": item.requires_human_review,
            "ai_review_data": item.ai_review_data or {},
            "created_at": item.created_at,
            "review_assigned_to_user_id": item.review_assigned_to_user_id,
            "review_assigned_to_name": reviewer_names.get(item.review_assigned_to_user_id),
            "review_assigned_at": item.review_assigned_at,
            "review_stage": item.review_stage or "queued",
            "review_history": (item.review_history or [])[-10:],
            **triage,
        })

    # Priority band first, then score, then the earliest SLA deadline, then oldest.
    band_order = {"P0": 0, "P1": 1, "P2": 2, "P3": 3, "P4": 4}
    def sort_key(row):
        remaining = row.get("sla_remaining_hours")
        created_at = row.get("created_at")
        if created_at is None:
            created_timestamp = float("inf")
        else:
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
            created_timestamp = created_at.timestamp()
        return (
            band_order.get(row.get("triage_band"), 5),
            -row.get("triage_score", 0),
            remaining if remaining is not None else float("inf"),
            created_timestamp,
        )
    result.sort(key=sort_key)
    return result


@router.post("/grievances/{grievance_id}/claim-review")
def claim_grievance_review(
    grievance_id: int,
    db: Session = Depends(get_db),
    system_admin: User = Depends(require_system_admin),
):
    """Atomically assign a pending review item to the current System Admin."""
    grievance = db.query(Grievance).filter(
        Grievance.id == grievance_id,
        Grievance.status == "pending_review",
    ).with_for_update().first()
    if not grievance:
        raise HTTPException(status_code=404, detail="Pending review grievance not found.")
    if grievance.review_assigned_to_user_id not in (None, system_admin.id):
        reviewer = db.query(User).filter(
            User.id == grievance.review_assigned_to_user_id
        ).first()
        raise HTTPException(
            status_code=409,
            detail=f"This grievance is already being reviewed by {reviewer.full_name if reviewer else 'another System Admin'}.",
        )

    now = datetime.now(timezone.utc)
    if grievance.review_assigned_to_user_id is None:
        grievance.review_assigned_to_user_id = system_admin.id
        grievance.review_assigned_at = now
        grievance.review_stage = "claimed"
        _append_review_history(grievance, system_admin, "claimed")
        db.commit()
    return {
        "success": True,
        "review_assigned_to_user_id": grievance.review_assigned_to_user_id,
        "review_assigned_to_name": system_admin.full_name,
        "review_stage": grievance.review_stage,
    }


@router.post("/grievances/{grievance_id}/release-review")
def release_grievance_review(
    grievance_id: int,
    db: Session = Depends(get_db),
    system_admin: User = Depends(require_system_admin),
):
    """Release a claimed review item back to the shared queue."""
    grievance = db.query(Grievance).filter(
        Grievance.id == grievance_id,
        Grievance.status == "pending_review",
    ).with_for_update().first()
    if not grievance:
        raise HTTPException(status_code=404, detail="Pending review grievance not found.")
    if grievance.review_assigned_to_user_id != system_admin.id:
        raise HTTPException(status_code=403, detail="Only the assigned reviewer can release this grievance.")

    _append_review_history(grievance, system_admin, "released")
    grievance.review_assigned_to_user_id = None
    grievance.review_assigned_at = None
    grievance.review_stage = "queued"
    db.commit()
    return {"success": True, "review_stage": "queued"}


@router.post("/grievances/{grievance_id}/request-information")
def request_grievance_information(
    grievance_id: int,
    payload: GrievanceInformationRequest,
    db: Session = Depends(get_db),
    system_admin: User = Depends(require_system_admin),
):
    """Pause the review decision and ask the citizen for a specific clarification."""
    grievance = db.query(Grievance).filter(
        Grievance.id == grievance_id,
        Grievance.status == "pending_review",
    ).with_for_update().first()
    if not grievance:
        raise HTTPException(status_code=404, detail="Pending review grievance not found.")
    if grievance.review_assigned_to_user_id != system_admin.id:
        raise HTTPException(status_code=409, detail="Claim this grievance before requesting information.")
    if grievance.review_stage == "awaiting_citizen":
        raise HTTPException(status_code=409, detail="This grievance is already waiting for a citizen response.")

    note = payload.note.strip()
    if len(note) < 10:
        raise HTTPException(status_code=422, detail="Explain what information the citizen needs to provide.")
    photo_required = bool(payload.require_photo) or any(
        term in note.casefold()
        for term in ("photo", "image", "picture", "photograph", "फोटो", "छायाचित्र")
    )
    now = datetime.now(timezone.utc)
    _append_review_history(
        grievance,
        system_admin,
        "information_requested",
        {"request_note": note, "requested_at": now.isoformat(), "require_photo": photo_required},
    )
    grievance.review_stage = "awaiting_citizen"
    db.add(Notification(
        user_id=grievance.citizen_id,
        grievance_id=grievance.id,
        type="review",
        title="Additional information needed for your grievance",
        message=(
            f"System Admin needs more information for grievance #{grievance.id}: "
            f"{note} " + ("A photo is also required. " if photo_required else "") + "Open the grievance details page to submit your response."
        )[:1000],
    ))
    db.commit()
    return {
        "success": True,
        "message": "Information request sent to the citizen.",
        "review_stage": grievance.review_stage,
    }


@router.post("/grievances/{grievance_id}/review")
def review_grievance(
    grievance_id: int,
    payload: GrievanceReviewRequest,
    db: Session = Depends(get_db),
    system_admin: User = Depends(require_system_admin),
    background_tasks: BackgroundTasks = None,
):
    """Approve and route, or reject, a grievance held for human review."""
    action = payload.action.strip().lower()
    if action not in {"approve", "reject"}:
        raise HTTPException(status_code=422, detail="Action must be approve or reject.")

    grievance = db.query(Grievance).filter(
        Grievance.id == grievance_id,
        Grievance.status == "pending_review",
    ).with_for_update().first()
    if not grievance:
        raise HTTPException(status_code=404, detail="Pending review grievance not found.")
    if grievance.review_assigned_to_user_id != system_admin.id:
        raise HTTPException(
            status_code=409,
            detail="Claim this grievance before completing its review. This prevents duplicate decisions.",
        )
    if grievance.review_stage == "awaiting_citizen":
        raise HTTPException(
            status_code=409,
            detail="This review is paused until the citizen responds to the information request.",
        )

    previous_grievance_status = grievance.status
    try:
        category = None
        if action == "approve":
            if not payload.category_code:
                raise HTTPException(status_code=422, detail="Select the correct official category before approval.")
            category = db.query(GrievanceCategory).filter(
                GrievanceCategory.category_code == payload.category_code.strip().upper()
            ).first()
            if not category:
                raise HTTPException(status_code=422, detail="The selected category is not in the official category master.")

            recommended = score_human_review_item(
                grievance, category=category, now=datetime.now(timezone.utc)
            )["recommended_priority"]
            selected_priority = payload.priority or recommended
            if selected_priority not in {"low", "medium", "high", "urgent", "critical"}:
                raise HTTPException(status_code=422, detail="Priority must be low, medium, high, urgent, or critical.")
            if selected_priority != recommended and not (payload.priority_override_reason or "").strip():
                raise HTTPException(
                    status_code=422,
                    detail="Explain why you are overriding the recommended priority.",
                )

            grievance.category_code = category.category_code
            grievance.department_id = category.responsible_department_id
            # Start the official resolution SLA from the original submission timestamp.
            sla_start = grievance.created_at or datetime.now(timezone.utc)
            grievance.sla_days_snapshot = int(category.sla_days)
            grievance.sla_due_at = sla_start + timedelta(days=int(category.sla_days))
            grievance.priority = selected_priority
            if selected_priority == "critical":
                grievance.priority = "urgent"
            grievance.status = "submitted"
            grievance.requires_human_review = False
            grievance.is_sensitive = bool(grievance.is_sensitive or category.sensitive)
            grievance.identity_hiding = bool(grievance.identity_hiding or category.identity_hiding)

            admins = db.query(DepartmentAdmin.user_id).filter(
                DepartmentAdmin.department_id == category.responsible_department_id
            ).all()
            for (admin_user_id,) in admins:
                db.add(Notification(
                    user_id=admin_user_id,
                    grievance_id=grievance.id,
                    type="assignment",
                    title="Reviewed grievance routed to your department",
                    message=f"System Admin approved grievance #{grievance.id} and sent it to your department queue.",
                ))
        else:
            if not payload.note or not payload.note.strip():
                raise HTTPException(status_code=422, detail="A rejection reason is required.")
            grievance.status = "rejected"
            grievance.review_note = payload.note.strip()

        grievance.reviewed_by_user_id = system_admin.id
        grievance.reviewed_at = datetime.now(timezone.utc)
        grievance.review_stage = "completed"
        if action == "approve":
            grievance.review_note = (payload.note or "").strip() or None
        _append_review_history(
            grievance,
            system_admin,
            "approved" if action == "approve" else "rejected",
            {
                "category_code": grievance.category_code,
                "priority": grievance.priority,
                "priority_override_reason": (payload.priority_override_reason or "").strip() or None,
                "review_note": (payload.note or "").strip() or None,
            },
        )
        email_event = queue_grievance_status_email_event(
            db, grievance, previous_grievance_status, grievance.status
        )
        db.commit()
        if action == "approve":
            # Human approval remains the explicit gate for clustering a reviewed
            # sensitive grievance. Clustering failure must not undo routing.
            try:
                clustering_result = cluster_grievance(
                    db, grievance, allow_reviewed_sensitive=True
                )
                review_data = dict(grievance.ai_review_data or {})
                review_data["incident_clustering"] = clustering_result
                grievance.ai_review_data = review_data
                db.commit()
            except Exception:
                db.rollback()
                clustering_result = {"status": "failed"}
        else:
            clustering_result = None
        if email_event is not None and background_tasks is not None:
            background_tasks.add_task(dispatch_automation_event, email_event.event_id)
        db.refresh(grievance)
        return {
            "message": "Grievance approved and routed." if action == "approve" else "Grievance rejected.",
            "grievance_id": grievance.id,
            "status": grievance.status,
            "department_id": grievance.department_id,
            "incident_clustering": clustering_result,
        }
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="Unable to complete grievance review.")


@router.get("/observability/traces")
def list_observability_traces(
    limit: int = 25,
    page: int = 1,
    db: Session = Depends(get_db),
    system_admin: User = Depends(require_system_admin),
):
    """Return real Langfuse v4 observations grouped into trace rows for System Admin."""
    del db
    if not 1 <= limit <= 100 or page < 1:
        raise HTTPException(status_code=422, detail="Invalid pagination values.")

    project_id = os.getenv("LANGFUSE_PROJECT_ID", "").strip()
    secret_key = os.getenv("LANGFUSE_SECRET_KEY", "").strip()
    base_url = os.getenv("LANGFUSE_BASE_URL", "https://cloud.langfuse.com").strip().rstrip("/")
    if (
        os.getenv("LANGFUSE_ENABLED", "true").strip().lower() in {"0", "false", "no"}
        or not project_id
        or not secret_key
    ):
        return {
            "available": False,
            "message": "Langfuse is not configured for this environment.",
            "traces": [],
            "metrics": {"total": 0, "successful": 0, "failed": 0, "average_latency_seconds": None},
        }

    now = datetime.now(timezone.utc)
    from_time = now - timedelta(days=1)
    try:
        response = httpx.get(
            f"{base_url}/api/public/v2/observations",
            params={
                "fromStartTime": from_time.isoformat(),
                "toStartTime": now.isoformat(),
                "limit": 1000,
                "fields": "core,basic,trace_context",
            },
            auth=(project_id, secret_key),
            headers={"langfuse-project-id": project_id},
            timeout=httpx.Timeout(20.0, connect=5.0),
        )
        response.raise_for_status()
        payload = response.json()
        observation_rows = payload.get("data", []) if isinstance(payload, dict) else []
        grouped = {}

        for observation in observation_rows:
            if not isinstance(observation, dict):
                continue
            trace_id = observation.get("traceId")
            if not trace_id:
                continue
            item = grouped.setdefault(trace_id, {
                "id": trace_id,
                "name": observation.get("traceName") or None,
                "timestamp": observation.get("startTime"),
                "start": None,
                "end": None,
                "failed": False,
            })
            start_value = observation.get("startTime")
            end_value = observation.get("endTime")
            if start_value and (item["start"] is None or start_value < item["start"]):
                item["start"] = start_value
                item["timestamp"] = start_value
            if end_value and (item["end"] is None or end_value > item["end"]):
                item["end"] = end_value
            if observation.get("parentObservationId") is None:
                item["name"] = item["name"] or observation.get("name")
            item["failed"] = item["failed"] or str(observation.get("level", "")).upper() == "ERROR"

        traces = []
        latencies = []
        failed_count = 0
        ordered = sorted(
            grouped.values(),
            key=lambda item: item["timestamp"] or "",
            reverse=True,
        )
        total_items = len(ordered)
        start_index = (page - 1) * limit
        selected = ordered[start_index:start_index + limit]
        for item in selected:
            latency = None
            if item["start"] and item["end"]:
                try:
                    latency = max(
                        0.0,
                        (datetime.fromisoformat(item["end"].replace("Z", "+00:00")) -
                         datetime.fromisoformat(item["start"].replace("Z", "+00:00"))).total_seconds(),
                    )
                except (TypeError, ValueError):
                    latency = None
            if latency is not None:
                latencies.append(latency)
            failed_count += int(item["failed"])
            traces.append({
                "id": item["id"],
                "name": item["name"] or "Grievance workflow",
                "timestamp": item["timestamp"],
                "latency": latency,
                "status": "failed" if item["failed"] else "recorded",
                "trace_url": f"{base_url}/project/{project_id}/traces/{item['id']}",
            })

        return {
            "available": True,
            "traces": traces,
            "pagination": {"page": page, "limit": limit, "total_items": total_items},
            "metrics": {
                "total": total_items,
                "successful": total_items - failed_count,
                "failed": failed_count,
                "average_latency_seconds": round(sum(latencies) / len(latencies), 3) if latencies else None,
            },
            "window": {"from": from_time.isoformat(), "to": now.isoformat()},
        }
    except httpx.HTTPStatusError as exc:
        logger_status = exc.response.status_code
        raise HTTPException(
            status_code=502,
            detail=f"Langfuse Observations API returned HTTP {logger_status}. Verify the project ID, secret key and regional base URL.",
        ) from exc
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(
            status_code=502,
            detail="Unable to retrieve observability data from Langfuse right now.",
        ) from exc
