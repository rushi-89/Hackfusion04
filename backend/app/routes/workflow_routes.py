import hashlib
import os
import secrets
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
import re

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.models.department import Department
from app.models.grievance import Grievance
from app.models.task_coordination import GrievanceTask
from app.models.role_profiles import DepartmentAdmin, Officer
from app.models.user import User
from app.models.user_security import StaffInvitation
from app.models.workflow import AutomationOutbox, CommunityPost, GrievanceSupporter, Notification, Resolution, ResolutionPhoto
from app.models.grievance_attachment import GrievanceAttachment
from app.models.incident import Incident, IncidentGrievance
from app.services.automation_outbox import dispatch_automation_event, queue_automation_event
from app.services.staff_invitations import build_staff_invitation_url
from app.services.grievance_email_events import queue_grievance_status_email_event
from app.services.resolution_recommendations import build_resolution_recommendation


router = APIRouter(prefix="/api/workflow", tags=["Grievance workflow"])
notifications_router = APIRouter(prefix="/api/notifications", tags=["Notifications"])

ALLOWED_PHOTO_TYPES = {"image/jpeg", "image/png", "image/webp"}
MAX_PHOTO_BYTES = 5 * 1024 * 1024


class AssignOfficerRequest(BaseModel):
    officer_id: int


class CompleteResolutionRequest(BaseModel):
    resolution_message: str = Field(min_length=10, max_length=5000)


class ConfirmResolutionRequest(BaseModel):
    rating: int | None = Field(default=None, ge=1, le=5)
    feedback: str | None = Field(default=None, max_length=2000)


class RequestResolutionReworkRequest(BaseModel):
    reason: str = Field(min_length=5, max_length=2000)

class UpdateRecommendationProgressRequest(BaseModel):
    completed_step_ids: list[str] = Field(default_factory=list, max_length=20)




def _department_id_for_admin(db: Session, user: User) -> int:
    profile = db.query(DepartmentAdmin).filter(
        DepartmentAdmin.user_id == user.id
    ).first()
    if not profile:
        raise HTTPException(status_code=403, detail="Department admin profile is missing.")
    return profile.department_id


def _notify(
    db: Session,
    user_id: int,
    grievance_id: int,
    notification_type: str,
    title: str,
    message: str,
) -> None:
    db.add(Notification(
        user_id=user_id,
        grievance_id=grievance_id,
        type=notification_type,
        title=title,
        message=message,
    ))

def _notify_grievance_citizens(db: Session, grievance: Grievance, notification_type: str, title: str, message: str) -> None:
    citizen_ids = {grievance.citizen_id}
    supporter_ids = db.query(GrievanceSupporter.citizen_id).filter(
        GrievanceSupporter.grievance_id == grievance.id
    ).all()
    citizen_ids.update(user_id for (user_id,) in supporter_ids)
    for user_id in citizen_ids:
        _notify(db, user_id, grievance.id, notification_type, title, message)


def _notify_department_admins(
    db: Session,
    department_id: int,
    grievance_id: int,
    notification_type: str,
    title: str,
    message: str,
) -> None:
    admins = db.query(DepartmentAdmin.user_id).filter(
        DepartmentAdmin.department_id == department_id
    ).all()
    for (user_id,) in admins:
        _notify(db, user_id, grievance_id, notification_type, title, message)


def _get_grievance(
    db: Session,
    grievance_id: int,
    *,
    lock: bool = False,
) -> Grievance:
    query = db.query(Grievance).filter(Grievance.id == grievance_id)
    if lock:
        query = query.with_for_update()
    grievance = query.first()
    if not grievance:
        raise HTTPException(status_code=404, detail="Grievance not found.")
    return grievance


def _get_resolution(db: Session, grievance_id: int) -> Resolution:
    resolution = db.query(Resolution).filter(
        Resolution.grievance_id == grievance_id
    ).first()
    if not resolution:
        raise HTTPException(status_code=404, detail="No officer has been assigned to this grievance yet.")
    return resolution


def _require_department_tasks_completed(db: Session, grievance_id: int) -> None:
    """Prevent the existing single-resolution workflow bypassing required sub-tasks."""
    pending_ids = [
        task_id
        for (task_id,) in db.query(GrievanceTask.id).filter(
            GrievanceTask.grievance_id == grievance_id,
            GrievanceTask.required_for_closure.is_(True),
            GrievanceTask.status != "completed",
        ).order_by(GrievanceTask.id).all()
    ]
    if pending_ids:
        preview = ", ".join(str(task_id) for task_id in pending_ids[:10])
        suffix = "…" if len(pending_ids) > 10 else ""
        raise HTTPException(
            status_code=409,
            detail=(
                "This grievance cannot proceed to resolution until all required "
                f"departmental tasks are completed. Pending task IDs: {preview}{suffix}"
            ),
        )


def _can_access_grievance(db: Session, user: User, grievance: Grievance) -> bool:
    if user.role == "system_admin":
        return True
    if user.role == "citizen":
        if grievance.citizen_id == user.id:
            return True
        return db.query(GrievanceSupporter.id).filter(
            GrievanceSupporter.grievance_id == grievance.id,
            GrievanceSupporter.citizen_id == user.id,
        ).first() is not None
    if user.role == "officer":
        return grievance.assigned_officer_id == user.id
    if user.role == "department_admin":
        return grievance.department_id == _department_id_for_admin(db, user)
    return False


def _require_assigned_officer(user: User, grievance: Grievance, resolution: Resolution) -> None:
    if user.role != "officer" or resolution.assigned_officer_id != user.id or grievance.assigned_officer_id != user.id:
        raise HTTPException(status_code=403, detail="Only the officer assigned to this task can perform this action.")


def _matches_image_signature(content_type: str, data: bytes) -> bool:
    if content_type == "image/jpeg":
        return data.startswith(b"\xff\xd8\xff")
    if content_type == "image/png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if content_type == "image/webp":
        return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    return False


@router.post("/grievances/{grievance_id}/attachments", status_code=201)
async def upload_grievance_attachment(
    grievance_id: int,
    file: UploadFile = File(...),
    latitude: float | None = Form(default=None),
    longitude: float | None = Form(default=None),
    location_accuracy_m: float | None = Form(default=None),
    for_review: bool = Form(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Upload optional citizen evidence; exact GPS is only stored when consented."""
    grievance = _get_grievance(db, grievance_id)
    if current_user.role != "citizen" or grievance.citizen_id != current_user.id:
        raise HTTPException(status_code=403, detail="Only the grievance owner can upload citizen evidence.")
    if for_review:
        if grievance.status != "pending_review":
            raise HTTPException(status_code=409, detail="This grievance is no longer waiting for human review.")
        latest_request = next(
            (event for event in reversed(grievance.review_history or [])
             if isinstance(event, dict) and event.get("action") == "information_requested"),
            None,
        )
        request_metadata = latest_request.get("metadata") if latest_request and isinstance(latest_request.get("metadata"), dict) else {}
        if not request_metadata.get("require_photo") or request_metadata.get("response"):
            raise HTTPException(status_code=409, detail="There is no open photo request for this grievance.")
    if file.content_type not in ALLOWED_PHOTO_TYPES:
        raise HTTPException(status_code=415, detail="Only JPG, PNG and WEBP images are accepted.")
    data = await file.read(MAX_PHOTO_BYTES + 1)
    if not data or len(data) > MAX_PHOTO_BYTES:
        raise HTTPException(status_code=413, detail="Each image must be 5 MB or smaller.")
    if not _matches_image_signature(file.content_type, data):
        raise HTTPException(status_code=415, detail="The uploaded file is not a valid supported image.")
    count = db.query(GrievanceAttachment.id).filter(GrievanceAttachment.grievance_id == grievance_id).count()
    if count >= (5 if for_review else 3):
        raise HTTPException(status_code=409, detail="The citizen photo limit has been reached for this grievance.")
    if (latitude is None) != (longitude is None):
        raise HTTPException(status_code=422, detail="Latitude and longitude must be provided together.")
    if latitude is not None and (not -90 <= latitude <= 90 or not -180 <= longitude <= 180):
        raise HTTPException(status_code=422, detail="GPS coordinates are invalid.")
    if location_accuracy_m is not None and (location_accuracy_m < 0 or location_accuracy_m > 100000):
        raise HTTPException(status_code=422, detail="GPS accuracy is invalid.")
    attachment = GrievanceAttachment(
        grievance_id=grievance_id,
        file_name=(file.filename or "citizen-evidence")[:255],
        content_type=file.content_type,
        file_size=len(data),
        file_data=data,
        latitude=latitude,
        longitude=longitude,
        location_accuracy_m=location_accuracy_m if latitude is not None else None,
        uploaded_by_user_id=current_user.id,
    )
    db.add(attachment)
    db.commit()
    db.refresh(attachment)
    return {"id": attachment.id, "file_name": attachment.file_name, "content_type": attachment.content_type, "file_size": attachment.file_size, "has_location": attachment.latitude is not None}


@router.get("/grievances/{grievance_id}/attachments")
def list_grievance_attachments(
    grievance_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    grievance = _get_grievance(db, grievance_id)
    if not _can_access_grievance(db, current_user, grievance):
        raise HTTPException(status_code=403, detail="You cannot access this grievance evidence.")
    rows = db.query(GrievanceAttachment).filter(GrievanceAttachment.grievance_id == grievance_id).order_by(GrievanceAttachment.uploaded_at).all()
    return [{"id": row.id, "file_name": row.file_name, "content_type": row.content_type, "file_size": row.file_size, "has_location": row.latitude is not None, "latitude": row.latitude, "longitude": row.longitude, "location_accuracy_m": row.location_accuracy_m, "uploaded_at": row.uploaded_at} for row in rows]


@router.get("/attachments/{attachment_id}")
def get_grievance_attachment(
    attachment_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    row = db.query(GrievanceAttachment).filter(GrievanceAttachment.id == attachment_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Attachment not found.")
    grievance = _get_grievance(db, row.grievance_id)
    if not _can_access_grievance(db, current_user, grievance):
        raise HTTPException(status_code=403, detail="You cannot access this grievance evidence.")
    from fastapi.responses import Response
    return Response(content=row.file_data, media_type=row.content_type, headers={"Content-Disposition": "inline"})


def _resolution_payload(db: Session, resolution: Resolution) -> dict:
    photos = db.query(ResolutionPhoto).filter(
        ResolutionPhoto.resolution_id == resolution.id
    ).order_by(ResolutionPhoto.photo_type).all()
    completed_by = None
    if resolution.completed_by_user_id:
        completed_by = db.query(User.full_name).filter(
            User.id == resolution.completed_by_user_id
        ).scalar()
    assigned_officer_name = db.query(User.full_name).filter(
        User.id == resolution.assigned_officer_id
    ).scalar()

    return {
        "id": resolution.id,
        "grievance_id": resolution.grievance_id,
        "assigned_officer_id": resolution.assigned_officer_id,
        "assigned_officer_name": assigned_officer_name,
        "assigned_by_user_id": resolution.assigned_by_user_id,
        "assigned_at": resolution.assigned_at or resolution.citizen_rework_requested_at or resolution.created_at,
        "updated_at": resolution.updated_at,
        "status": resolution.status,
        "department_approved_at": resolution.department_approved_at,
        "department_approved_by_user_id": resolution.department_approved_by_user_id,
        "department_review_note": resolution.department_review_note,
        "resolution_message": resolution.resolution_message,
        "citizen_feedback": resolution.citizen_feedback,
        "citizen_rating": resolution.citizen_rating,
        "citizen_rework_note": resolution.citizen_rework_note,
        "citizen_rework_requested_at": resolution.citizen_rework_requested_at,
        "citizen_rework_requested_by_user_id": resolution.citizen_rework_requested_by_user_id,
        "citizen_rework_count": resolution.citizen_rework_count or 0,
        "start_at": resolution.start_at,
        "completed_at": resolution.completed_at,
        "completed_by_user_id": resolution.completed_by_user_id,
        "completed_by": completed_by,
        "citizen_confirmed_at": resolution.citizen_confirmed_at,
        "citizen_confirmed_by_user_id": resolution.citizen_confirmed_by_user_id,
        "photos": [
            {
                "id": photo.id,
                "photo_type": photo.photo_type,
                "file_name": photo.file_name,
                "content_type": photo.content_type,
                "file_size": photo.file_size,
                "uploaded_at": photo.uploaded_at,
            }
            for photo in photos
        ],
    }


@router.get("/officers")
def get_department_officers(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role != "department_admin":
        raise HTTPException(status_code=403, detail="Only department admins can view their officer workload.")

    department_id = _department_id_for_admin(db, current_user)
    workload_rows = db.query(
        Resolution.assigned_officer_id,
        func.count(Resolution.id),
    ).filter(
        Resolution.status.in_(["assigned", "in_progress"])
    ).group_by(Resolution.assigned_officer_id).all()
    workload = {user_id: count for user_id, count in workload_rows}

    records = db.query(Officer, User).join(
        User, User.id == Officer.user_id
    ).filter(
        Officer.department_id == department_id,
        User.role == "officer",
    ).all()

    officers = []
    for profile, user in records:
        account_status = "active" if user.is_active else (
            "pending_activation" if profile.activation_pending else "inactive"
        )
        eligible = (
            profile.availability_status == "available"
            and (user.is_active or profile.activation_pending)
        )
        officers.append({
            "user_id": profile.user_id,
            "full_name": user.full_name,
            "email": user.email,
            "designation": profile.designation,
            "availability_status": profile.availability_status,
            "account_status": account_status,
            "active_task_count": workload.get(profile.user_id, 0),
            "eligible_for_assignment": eligible,
        })

    officers.sort(key=lambda item: (
        not item["eligible_for_assignment"],
        item["account_status"] == "pending_activation",
        item["active_task_count"],
        item["full_name"].lower(),
    ))
    return officers




@router.get("/officers/me")
def get_my_officer_status(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role != "officer":
        raise HTTPException(status_code=403, detail="Officer access required.")
    profile = db.query(Officer).filter(Officer.user_id == current_user.id).first()
    if not profile:
        raise HTTPException(status_code=403, detail="Officer profile is missing.")
    return {"availability_status": profile.availability_status}


class AvailabilityRequest(BaseModel):
    availability_status: str


@router.patch("/officers/availability")
def update_officer_availability(
    data: AvailabilityRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role != "officer":
        raise HTTPException(status_code=403, detail="Only officers can update their availability.")
    if data.availability_status not in {"available", "busy", "on_leave"}:
        raise HTTPException(status_code=422, detail="Choose available, busy, or on_leave.")
    profile = db.query(Officer).filter(Officer.user_id == current_user.id).first()
    if not profile:
        raise HTTPException(status_code=403, detail="Officer profile is missing.")
    profile.availability_status = data.availability_status
    db.commit()
    return {"availability_status": profile.availability_status}


@router.post("/grievances/{grievance_id}/assign")
def assign_grievance(
    grievance_id: int,
    data: AssignOfficerRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role != "department_admin":
        raise HTTPException(status_code=403, detail="Only department admins can assign grievance work.")

    department_id = _department_id_for_admin(db, current_user)
    grievance = _get_grievance(db, grievance_id)
    if grievance.department_id != department_id:
        raise HTTPException(status_code=404, detail="Grievance not found in your department.")
    if grievance.requires_human_review or grievance.status == "pending_review":
        raise HTTPException(status_code=409, detail="This grievance must be reviewed by the System Admin before department assignment.")
    if grievance.status not in {"submitted", "assigned"}:
        raise HTTPException(status_code=409, detail="This grievance is no longer waiting for assignment.")

    officer = db.query(Officer).filter(
        Officer.user_id == data.officer_id,
        Officer.department_id == department_id,
        Officer.availability_status == "available",
    ).first()
    officer_user = db.query(User).filter(
        User.id == data.officer_id,
        User.role == "officer",
    ).first()
    if not officer or not officer_user:
        raise HTTPException(status_code=409, detail="This officer is not available in your department.")

    is_pending_activation = not officer_user.is_active and officer.activation_pending
    if not officer_user.is_active and not is_pending_activation:
        raise HTTPException(status_code=409, detail="This officer account is inactive and cannot be assigned.")
    if officer_user.is_active and officer.availability_status != "available":
        raise HTTPException(status_code=409, detail="This officer is not currently available for assignment.")

    resolution = db.query(Resolution).filter(
        Resolution.grievance_id == grievance.id
    ).first()
    if resolution and resolution.status in {"in_progress", "awaiting_citizen", "resolved"}:
        raise HTTPException(status_code=409, detail="Work has already started. This task cannot be reassigned.")
    if (
        resolution
        and resolution.assigned_officer_id == officer.user_id
        and resolution.status == "assigned"
        and grievance.status == "assigned"
    ):
        return _resolution_payload(db, resolution)

    previous_officer_id = resolution.assigned_officer_id if resolution else None
    previous_grievance_status = grievance.status
    now = datetime.now(timezone.utc)
    if previous_officer_id and previous_officer_id != officer.user_id:
        previous_profile = db.query(Officer).filter(
            Officer.user_id == previous_officer_id
        ).first()
        if previous_profile and previous_profile.activation_pending:
            previous_profile.availability_status = "available"
            db.query(StaffInvitation).filter(
                StaffInvitation.user_id == previous_officer_id,
                StaffInvitation.accepted_at.is_(None),
                StaffInvitation.revoked_at.is_(None),
            ).update({"revoked_at": now}, synchronize_session=False)

    activation_url = None
    invitation_expires_at = None
    if is_pending_activation:
        raw_token = secrets.token_urlsafe(32)
        invitation_expires_at = now + timedelta(hours=24)
        try:
            activation_url = build_staff_invitation_url(raw_token)
        except RuntimeError as exc:
            db.rollback()
            raise HTTPException(status_code=503, detail=str(exc)) from exc

        db.query(StaffInvitation).filter(
            StaffInvitation.user_id == officer_user.id,
            StaffInvitation.accepted_at.is_(None),
            StaffInvitation.revoked_at.is_(None),
        ).update({"revoked_at": now}, synchronize_session=False)
        db.add(StaffInvitation(
            user_id=officer_user.id,
            email=officer_user.email,
            full_name=officer_user.full_name,
            role="officer",
            department_id=department_id,
            token_hash=hashlib.sha256(raw_token.encode("utf-8")).hexdigest(),
            expires_at=invitation_expires_at,
            created_by_user_id=current_user.id,
        ))
        # Do not issue another assignment while this officer is activating.
        officer.availability_status = "busy"

    if resolution is None:
        resolution = Resolution(
            grievance_id=grievance.id,
            assigned_officer_id=officer.user_id,
            assigned_by_user_id=current_user.id,
            assigned_at=now,
            status="assigned",
        )
        db.add(resolution)
    else:
        resolution.assigned_officer_id = officer.user_id
        resolution.assigned_by_user_id = current_user.id
        resolution.assigned_at = now
        resolution.ai_recommendation = None
        resolution.ai_recommendation_generated_at = None
        resolution.status = "assigned"

    grievance.assigned_officer_id = officer.user_id
    grievance.status = "assigned"
    citizen_status_event = queue_grievance_status_email_event(
        db, grievance, previous_grievance_status, grievance.status
    )

    if previous_officer_id and previous_officer_id != officer.user_id:
        _notify(db, previous_officer_id, grievance.id, "status", "Task reassigned",
                f"Grievance #{grievance.id} has been reassigned to another officer.")
    _notify(db, officer.user_id, grievance.id, "assignment", "New grievance assigned",
            f"You have been assigned grievance #{grievance.id}: {grievance.title}.")
    _notify_grievance_citizens(db, grievance, "assignment", "Officer assigned",
            f"An officer has been assigned to grievance #{grievance.id}.")

    department = db.query(Department).filter(Department.id == department_id).first()
    frontend_origin = next(
        (origin.strip().rstrip("/") for origin in os.getenv("FRONTEND_ORIGINS", "").split(",") if origin.strip()),
        "",
    )
    is_sensitive = bool(grievance.is_sensitive or grievance.identity_hiding)
    automation_data = {
        "recipient": {"name": officer_user.full_name, "email": officer_user.email},
        "assignment": {
            "assigned_by": current_user.full_name,
            "department_name": department.name if department else "",
        },
        "grievance": {
            "id": grievance.id,
            "reference": f"GRV-{grievance.id:06d}",
            "department_name": department.name if department else "",
            "category_code": None if is_sensitive else grievance.category_code,
            "location": None if is_sensitive else grievance.location,
            "priority": grievance.priority,
            "sensitive": is_sensitive,
        },
        "activation": {
            "required": is_pending_activation,
            "url": activation_url,
            "expires_at": invitation_expires_at.isoformat() if invitation_expires_at else None,
        },
        "dashboard_url": frontend_origin,
    }

    try:
        automation_event = queue_automation_event(
            db,
            event_type="grievance.officer_assigned",
            data=automation_data,
        )
        db.commit()
    except RuntimeError as exc:
        db.rollback()
        raise HTTPException(
            status_code=503,
            detail="The assignment email cannot be queued securely. Configure AUTOMATION_EVENT_ENCRYPTION_KEY or MFA_ENCRYPTION_KEY in Render.",
        ) from exc
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="Unable to save the officer assignment and notification event.")

    db.refresh(resolution)
    background_tasks.add_task(dispatch_automation_event, automation_event.event_id)
    if citizen_status_event is not None:
        background_tasks.add_task(dispatch_automation_event, citizen_status_event.event_id)
    result = _resolution_payload(db, resolution)
    result["automation_event_id"] = automation_event.event_id
    result["notification_status"] = "queued"
    result["activation_required"] = is_pending_activation
    return result




@router.post("/automation-events/retry-pending")
def retry_pending_automation_events(
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Retry queued events after n8n webhook settings have been configured."""
    if current_user.role != "system_admin":
        raise HTTPException(status_code=403, detail="Only the System Admin can retry automation events.")
    pending_events = db.query(AutomationOutbox).filter(
        AutomationOutbox.status == "pending"
    ).order_by(AutomationOutbox.created_at.asc()).limit(50).all()
    for event in pending_events:
        background_tasks.add_task(dispatch_automation_event, event.event_id)
    return {"queued_count": len(pending_events)}


@router.get("/resolution-approvals")
def get_department_resolution_approvals(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List individual grievance resolutions awaiting this department's review.

    Resolution.status is the workflow source of truth. Do not depend on the
    denormalized Grievance.status here: older/manual incident updates may have
    left those two status fields out of sync.
    """
    if current_user.role != "department_admin":
        raise HTTPException(status_code=403, detail="Only department admins can view resolution approvals.")
    department_id = _department_id_for_admin(db, current_user)
    rows = (
        db.query(Grievance, Resolution)
        .join(Resolution, Resolution.grievance_id == Grievance.id)
        .filter(
            Grievance.department_id == department_id,
            Grievance.status != "pending_review",
            Resolution.status == "awaiting_department",
        )
        .order_by(Resolution.completed_at.asc(), Grievance.created_at.asc())
        .all()
    )
    return [
        {
            "id": grievance.id,
            "title": grievance.title,
            "description": grievance.description,
            "category_code": grievance.category_code,
            "priority": grievance.priority,
            "status": "awaiting_department",
            "location": grievance.location,
            "assigned_officer_id": grievance.assigned_officer_id,
            "created_at": grievance.created_at,
            "resolution_status": resolution.status,
        }
        for grievance, resolution in rows
    ]


@router.get("/resolved-issues")
def get_department_resolved_issues(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List citizen-confirmed resolved grievances for the department's history."""
    if current_user.role != "department_admin":
        raise HTTPException(status_code=403, detail="Only department admins can view resolved issues.")
    department_id = _department_id_for_admin(db, current_user)
    rows = (
        db.query(Grievance, Resolution)
        .join(Resolution, Resolution.grievance_id == Grievance.id)
        .filter(
            Grievance.department_id == department_id,
            Grievance.status != "pending_review",
            Resolution.status == "resolved",
        )
        .order_by(Resolution.citizen_confirmed_at.desc(), Grievance.created_at.desc())
        .limit(200)
        .all()
    )
    return [
        {
            "id": grievance.id,
            "title": grievance.title,
            "description": grievance.description,
            "category_code": grievance.category_code,
            "priority": grievance.priority,
            "status": "resolved",
            "location": grievance.location,
            "assigned_officer_id": grievance.assigned_officer_id,
            "created_at": grievance.created_at,
            "resolution_message": resolution.resolution_message,
            "completed_at": resolution.completed_at,
            "completed_by_user_id": resolution.completed_by_user_id,
            "department_approved_at": resolution.department_approved_at,
            "citizen_confirmed_at": resolution.citizen_confirmed_at,
            "citizen_rating": resolution.citizen_rating,
            "citizen_feedback": resolution.citizen_feedback,
        }
        for grievance, resolution in rows
    ]


@router.get("/grievances/{grievance_id}/resolution")
def get_grievance_resolution(
    grievance_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    grievance = _get_grievance(db, grievance_id)
    if not _can_access_grievance(db, current_user, grievance):
        raise HTTPException(status_code=404, detail="Grievance not found.")
    resolution = db.query(Resolution).filter(
        Resolution.grievance_id == grievance.id
    ).first()
    return {"resolution": _resolution_payload(db, resolution) if resolution else None}


@router.get("/grievances/{grievance_id}/resolution-recommendations")
def get_resolution_recommendations(grievance_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    grievance = _get_grievance(db, grievance_id)
    resolution = _get_resolution(db, grievance_id)
    _require_assigned_officer(current_user, grievance, resolution)
    return {"recommendation": resolution.ai_recommendation, "generated_at": resolution.ai_recommendation_generated_at}


@router.post("/grievances/{grievance_id}/resolution-recommendations/generate")
def generate_resolution_recommendations(grievance_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    grievance = _get_grievance(db, grievance_id)
    resolution = _get_resolution(db, grievance_id)
    _require_assigned_officer(current_user, grievance, resolution)

    if grievance.is_sensitive or grievance.identity_hiding or grievance.requires_human_review:
        raise HTTPException(status_code=409, detail="AI recommendations are unavailable for protected or human-review grievances.")
    if resolution.status not in {"assigned", "in_progress"}:
        raise HTTPException(status_code=409, detail="Recommendations can only be generated while the assigned task is active.")

    profile = db.query(Officer).filter(Officer.user_id == current_user.id).first()
    if not profile:
        raise HTTPException(status_code=403, detail="Officer profile is missing.")
    try:
        recommendation = build_resolution_recommendation(
            db=db, grievance=grievance, resolution=resolution,
            officer=current_user, officer_profile=profile,
        )
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=503, detail="Unable to prepare the AI resolution plan. Please retry or use the standard workflow.") from exc

    resolution.ai_recommendation = recommendation
    resolution.ai_recommendation_generated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(resolution)
    return {"recommendation": resolution.ai_recommendation, "generated_at": resolution.ai_recommendation_generated_at}


@router.patch("/grievances/{grievance_id}/resolution-recommendations/progress")
def update_resolution_recommendation_progress(grievance_id: int, data: UpdateRecommendationProgressRequest, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    grievance = _get_grievance(db, grievance_id)
    resolution = _get_resolution(db, grievance_id)
    _require_assigned_officer(current_user, grievance, resolution)
    existing = resolution.ai_recommendation
    if not isinstance(existing, dict):
        raise HTTPException(status_code=404, detail="Generate a resolution plan before updating its checklist.")

    valid_ids = {
        item.get("step_id") for item in existing.get("steps", [])
        if isinstance(item, dict) and item.get("step_id")
    }
    completed = set(data.completed_step_ids)
    if not completed.issubset(valid_ids):
        raise HTTPException(status_code=422, detail="Checklist contains an unknown recommendation step.")
    updated = dict(existing)
    updated["completed_step_ids"] = sorted(completed)
    updated["progress_updated_at"] = datetime.now(timezone.utc).isoformat()
    resolution.ai_recommendation = updated
    db.commit()
    db.refresh(resolution)
    return {"recommendation": resolution.ai_recommendation}


@router.post("/grievances/{grievance_id}/start")
def start_resolution_work(
    grievance_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    background_tasks: BackgroundTasks = None,
):
    grievance = _get_grievance(db, grievance_id)
    resolution = _get_resolution(db, grievance_id)
    _require_assigned_officer(current_user, grievance, resolution)
    previous_grievance_status = grievance.status
    if resolution.status != "assigned":
        raise HTTPException(status_code=409, detail="This task is not waiting to be started.")
    resolution.start_at = datetime.now(timezone.utc)
    resolution.status = "in_progress"
    grievance.status = "in_progress"
    _notify_grievance_citizens(db, grievance, "status", "Work started",
            f"The officer has started work on grievance #{grievance.id}.")
    _notify_department_admins(db, grievance.department_id, grievance.id, "status",
                              "Officer started work", f"Work has started on grievance #{grievance.id}.")
    email_event = queue_grievance_status_email_event(
        db, grievance, previous_grievance_status, grievance.status
    )
    db.commit()
    if email_event is not None and background_tasks is not None:
        background_tasks.add_task(dispatch_automation_event, email_event.event_id)
    db.refresh(resolution)
    return _resolution_payload(db, resolution)


@router.post("/grievances/{grievance_id}/photos")
def upload_resolution_photo(
    grievance_id: int,
    photo_type: str = Form(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    grievance = _get_grievance(db, grievance_id)
    resolution = _get_resolution(db, grievance_id)
    _require_assigned_officer(current_user, grievance, resolution)
    if resolution.status != "in_progress":
        raise HTTPException(status_code=409, detail="Start the task before uploading proof photos.")
    photo_type = photo_type.strip().lower()
    if photo_type not in {"before", "after"}:
        raise HTTPException(status_code=422, detail="Photo type must be before or after.")
    if file.content_type not in ALLOWED_PHOTO_TYPES:
        raise HTTPException(status_code=415, detail="Upload a JPG, PNG, or WEBP image.")
    file_data = file.file.read(MAX_PHOTO_BYTES + 1)
    if not file_data:
        raise HTTPException(status_code=422, detail="The selected image is empty.")
    if len(file_data) > MAX_PHOTO_BYTES:
        raise HTTPException(status_code=413, detail="Each proof photo must be 5 MB or smaller.")
    if not _matches_image_signature(file.content_type, file_data):
        raise HTTPException(status_code=415, detail="The uploaded file does not contain a valid JPG, PNG, or WEBP image.")

    photo = db.query(ResolutionPhoto).filter(
        ResolutionPhoto.resolution_id == resolution.id,
        ResolutionPhoto.photo_type == photo_type,
    ).first()
    original_name = Path(file.filename or f"{photo_type}.jpg").name
    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", original_name)[:255] or f"{photo_type}.jpg"
    if photo is None:
        photo = ResolutionPhoto(
            resolution_id=resolution.id,
            photo_type=photo_type,
            file_name=safe_name,
            content_type=file.content_type,
            file_size=len(file_data),
            file_data=file_data,
            uploaded_by_user_id=current_user.id,
        )
        db.add(photo)
    else:
        photo.file_name = safe_name
        photo.content_type = file.content_type
        photo.file_size = len(file_data)
        photo.file_data = file_data
        photo.uploaded_by_user_id = current_user.id
        photo.uploaded_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(photo)
    return {
        "id": photo.id,
        "photo_type": photo.photo_type,
        "file_name": photo.file_name,
        "file_size": photo.file_size,
        "uploaded_at": photo.uploaded_at,
    }


@router.post("/grievances/{grievance_id}/complete")
def complete_resolution(
    grievance_id: int,
    data: CompleteResolutionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    background_tasks: BackgroundTasks = None,
):
    grievance = _get_grievance(db, grievance_id, lock=True)
    resolution = _get_resolution(db, grievance_id)
    _require_assigned_officer(current_user, grievance, resolution)
    previous_grievance_status = grievance.status
    if resolution.status != "in_progress" or not resolution.start_at:
        raise HTTPException(status_code=409, detail="Start the task before submitting completion.")
    _require_department_tasks_completed(db, grievance.id)
    resolution.resolution_message = data.resolution_message.strip()
    resolution.completed_at = datetime.now(timezone.utc)
    resolution.completed_by_user_id = current_user.id
    resolution.status = "awaiting_department"
    grievance.status = "awaiting_department"
    _notify_grievance_citizens(db, grievance, "resolution", "Officer submitted completion evidence",
                               f"The officer submitted completion details for grievance #{grievance.id}. The department will review the proof before asking you to confirm.")
    _notify_department_admins(db, grievance.department_id, grievance.id, "resolution",
                              "Resolution evidence needs approval", f"Grievance #{grievance.id} is waiting for department review of the officer's completion evidence.")
    email_event = queue_grievance_status_email_event(
        db, grievance, previous_grievance_status, grievance.status
    )
    db.commit()
    if email_event is not None and background_tasks is not None:
        background_tasks.add_task(dispatch_automation_event, email_event.event_id)
    db.refresh(resolution)
    return _resolution_payload(db, resolution)


class DepartmentApprovalRequest(BaseModel):
    review_note: str | None = Field(default=None, max_length=2000)


@router.post("/grievances/{grievance_id}/approve-resolution")
def approve_resolution(
    grievance_id: int,
    data: DepartmentApprovalRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    background_tasks: BackgroundTasks = None,
):
    if current_user.role != "department_admin":
        raise HTTPException(status_code=403, detail="Only the department admin can approve completion evidence.")
    department_id = _department_id_for_admin(db, current_user)
    grievance = _get_grievance(db, grievance_id, lock=True)
    if grievance.department_id != department_id:
        raise HTTPException(status_code=404, detail="Grievance not found in your department.")
    resolution = _get_resolution(db, grievance_id)
    previous_grievance_status = grievance.status
    if resolution.status != "awaiting_department":
        raise HTTPException(status_code=409, detail="This resolution is not waiting for department approval.")
    _require_department_tasks_completed(db, grievance.id)
    resolution.department_approved_at = datetime.now(timezone.utc)
    resolution.department_approved_by_user_id = current_user.id
    resolution.department_review_note = data.review_note.strip() if data.review_note else None
    resolution.status = "awaiting_citizen"
    grievance.status = "awaiting_citizen"

    # Publish the officer's verified completion message to the local feed only
    # after this department approval. Sensitive/identity-hidden reports and
    # records without citizen-consented GPS coordinates never enter the feed.
    if (
        grievance.latitude is not None
        and grievance.longitude is not None
        and not grievance.is_sensitive
        and not grievance.identity_hiding
        and resolution.resolution_message
    ):
        existing_post = db.query(CommunityPost).filter(
            CommunityPost.resolution_id == resolution.id
        ).first()
        if existing_post is None:
            db.add(CommunityPost(
                resolution_id=resolution.id,
                grievance_id=grievance.id,
                published_by_user_id=current_user.id,
                message=resolution.resolution_message.strip(),
            ))

    _notify_grievance_citizens(db, grievance, "resolution", "Resolution ready for your confirmation",
            f"The department approved the officer's completion evidence for grievance #{grievance.id}. Review the message and photos.")
    email_event = queue_grievance_status_email_event(
        db, grievance, previous_grievance_status, grievance.status
    )
    db.commit()
    if email_event is not None and background_tasks is not None:
        background_tasks.add_task(dispatch_automation_event, email_event.event_id)
    db.refresh(resolution)
    return _resolution_payload(db, resolution)


@router.post("/grievances/{grievance_id}/confirm")
def confirm_resolution(
    grievance_id: int,
    data: ConfirmResolutionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    background_tasks: BackgroundTasks = None,
):
    if current_user.role != "citizen":
        raise HTTPException(status_code=403, detail="Only a citizen linked to this grievance can confirm it.")
    grievance = _get_grievance(db, grievance_id, lock=True)
    is_original_citizen = grievance.citizen_id == current_user.id
    is_supporter = db.query(GrievanceSupporter.id).filter(
        GrievanceSupporter.grievance_id == grievance.id,
        GrievanceSupporter.citizen_id == current_user.id,
    ).first() is not None
    if not is_original_citizen and not is_supporter:
        raise HTTPException(status_code=404, detail="Grievance not found.")
    resolution = _get_resolution(db, grievance_id)
    previous_grievance_status = grievance.status
    if resolution.status != "awaiting_citizen":
        raise HTTPException(status_code=409, detail="This grievance is not waiting for citizen confirmation.")
    _require_department_tasks_completed(db, grievance.id)
    resolution.status = "resolved"
    resolution.citizen_confirmed_at = datetime.now(timezone.utc)
    resolution.citizen_confirmed_by_user_id = current_user.id
    if data.rating is not None:
        resolution.citizen_rating = data.rating
    if data.feedback and data.feedback.strip():
        resolution.citizen_feedback = data.feedback.strip()
    grievance.status = "resolved"
    incident_link = db.query(IncidentGrievance).filter(
        IncidentGrievance.grievance_id == grievance.id,
        IncidentGrievance.link_status == "confirmed",
    ).first()
    if incident_link:
        incident = db.query(Incident).filter(Incident.id == incident_link.incident_id).first()
        linked_statuses = db.query(Resolution.status).join(
            IncidentGrievance, IncidentGrievance.grievance_id == Resolution.grievance_id
        ).filter(
            IncidentGrievance.incident_id == incident_link.incident_id,
            IncidentGrievance.link_status == "confirmed",
        ).all()
        if incident and linked_statuses and all(status == "resolved" for (status,) in linked_statuses):
            incident.status = "resolved"
    _notify_grievance_citizens(db, grievance, "resolution", "Grievance marked resolved",
                               f"A linked citizen confirmed resolution of grievance #{grievance.id}.")
    _notify(db, resolution.assigned_officer_id, grievance.id, "resolution", "Citizen confirmed resolution",
            f"The citizen confirmed that grievance #{grievance.id} is resolved.")
    _notify_department_admins(db, grievance.department_id, grievance.id, "resolution",
                              "Grievance resolved", f"The citizen confirmed resolution of grievance #{grievance.id}.")
    email_event = queue_grievance_status_email_event(
        db, grievance, previous_grievance_status, grievance.status
    )
    db.commit()
    if email_event is not None and background_tasks is not None:
        background_tasks.add_task(dispatch_automation_event, email_event.event_id)
    db.refresh(resolution)
    return _resolution_payload(db, resolution)




@router.post("/grievances/{grievance_id}/request-rework")
def request_resolution_rework(
    grievance_id: int,
    data: RequestResolutionReworkRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    background_tasks: BackgroundTasks = None,
):
    """Return a department-approved resolution to the officer when it is incomplete."""
    if current_user.role != "citizen":
        raise HTTPException(status_code=403, detail="Only a linked citizen can request additional work.")

    grievance = _get_grievance(db, grievance_id)
    is_original_citizen = grievance.citizen_id == current_user.id
    is_supporter = db.query(GrievanceSupporter.id).filter(
        GrievanceSupporter.grievance_id == grievance.id,
        GrievanceSupporter.citizen_id == current_user.id,
    ).first() is not None
    if not is_original_citizen and not is_supporter:
        raise HTTPException(status_code=404, detail="Grievance not found.")

    resolution = _get_resolution(db, grievance_id)
    if resolution.status != "awaiting_citizen":
        raise HTTPException(
            status_code=409,
            detail="Additional work can only be requested after the department approves the completion evidence.",
        )

    reason = data.reason.strip()
    if len(reason) < 5:
        raise HTTPException(status_code=422, detail="Please explain what remains incomplete in at least 5 characters.")

    previous_grievance_status = grievance.status
    resolution.citizen_rework_note = reason
    rework_assigned_at = datetime.now(timezone.utc)
    resolution.citizen_rework_requested_at = rework_assigned_at
    resolution.assigned_at = rework_assigned_at
    resolution.citizen_rework_requested_by_user_id = current_user.id
    resolution.citizen_rework_count = (resolution.citizen_rework_count or 0) + 1
    resolution.ai_recommendation = None
    resolution.ai_recommendation_generated_at = None

    # Return the existing task to its assigned state and start a fresh work cycle.
    resolution.status = "assigned"
    resolution.resolution_message = None
    resolution.start_at = None
    resolution.completed_at = None
    resolution.completed_by_user_id = None
    resolution.department_approved_at = None
    resolution.department_approved_by_user_id = None
    resolution.department_review_note = None
    resolution.citizen_confirmed_at = None
    resolution.citizen_confirmed_by_user_id = None
    # Previous proof belongs to the completed attempt, not the new rework cycle.
    db.query(ResolutionPhoto).filter(
        ResolutionPhoto.resolution_id == resolution.id
    ).delete(synchronize_session=False)
    grievance.status = "assigned"
    incident_link = db.query(IncidentGrievance).filter(
        IncidentGrievance.grievance_id == grievance.id,
        IncidentGrievance.link_status == "confirmed",
    ).first()
    if incident_link:
        incident = db.query(Incident).filter(Incident.id == incident_link.incident_id).first()
        if incident:
            incident.status = "in_progress"

    _notify_grievance_citizens(
        db, grievance, "resolution", "Additional work requested",
        f"A citizen requested further work on grievance #{grievance.id}. The officer has been notified.",
    )
    _notify(
        db, resolution.assigned_officer_id, grievance.id, "resolution",
        "Further work requested by citizen",
        f"The citizen reported that completion of grievance #{grievance.id} is not yet satisfactory. Review the feedback in the grievance.",
    )
    _notify_department_admins(
        db, grievance.department_id, grievance.id, "resolution",
        "Citizen requested further work",
        f"A citizen requested additional work on grievance #{grievance.id}.",
    )

    email_event = queue_grievance_status_email_event(
        db, grievance, previous_grievance_status, grievance.status
    )
    db.commit()
    if email_event is not None and background_tasks is not None:
        background_tasks.add_task(dispatch_automation_event, email_event.event_id)
    db.refresh(resolution)
    return _resolution_payload(db, resolution)


@router.get("/photos/{photo_id}")
def get_resolution_photo(
    photo_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    photo = db.query(ResolutionPhoto).filter(ResolutionPhoto.id == photo_id).first()
    if not photo:
        raise HTTPException(status_code=404, detail="Photo not found.")
    resolution = db.query(Resolution).filter(Resolution.id == photo.resolution_id).first()
    grievance = _get_grievance(db, resolution.grievance_id)
    if not _can_access_grievance(db, current_user, grievance):
        raise HTTPException(status_code=404, detail="Photo not found.")
    return StreamingResponse(
        BytesIO(photo.file_data),
        media_type=photo.content_type,
        headers={
            "Content-Disposition": f'inline; filename="{photo.file_name}"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@notifications_router.get("/")
def get_notifications(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    rows = db.query(Notification).filter(
        Notification.user_id == current_user.id
    ).order_by(Notification.created_at.desc()).limit(100).all()
    return [
        {
            "id": item.id,
            "type": item.type,
            "title": item.title,
            "message": item.message,
            "grievance_id": item.grievance_id,
            "is_read": item.is_read,
            "created_at": item.created_at,
        }
        for item in rows
    ]


@notifications_router.patch("/{notification_id}/read")
def mark_notification_read(
    notification_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    item = db.query(Notification).filter(
        Notification.id == notification_id,
        Notification.user_id == current_user.id,
    ).first()
    if not item:
        raise HTTPException(status_code=404, detail="Notification not found.")
    item.is_read = True
    db.commit()
    return {"success": True}


@notifications_router.post("/read-all")
def mark_all_notifications_read(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    db.query(Notification).filter(
        Notification.user_id == current_user.id,
        Notification.is_read.is_(False),
    ).update({"is_read": True}, synchronize_session=False)
    db.commit()
    return {"success": True}
