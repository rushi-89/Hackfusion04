from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
import re

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.models.grievance import Grievance
from app.models.role_profiles import DepartmentAdmin, Officer
from app.models.user import User
from app.models.workflow import GrievanceSupporter, Notification, Resolution, ResolutionPhoto


router = APIRouter(prefix="/api/workflow", tags=["Grievance workflow"])
notifications_router = APIRouter(prefix="/api/notifications", tags=["Notifications"])

ALLOWED_PHOTO_TYPES = {"image/jpeg", "image/png", "image/webp"}
MAX_PHOTO_BYTES = 5 * 1024 * 1024


class AssignOfficerRequest(BaseModel):
    officer_id: int


class CompleteResolutionRequest(BaseModel):
    resolution_message: str = Field(min_length=10, max_length=5000)


class ConfirmResolutionRequest(BaseModel):
    feedback: str | None = Field(default=None, max_length=2000)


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


def _get_grievance(db: Session, grievance_id: int) -> Grievance:
    grievance = db.query(Grievance).filter(Grievance.id == grievance_id).first()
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
        "status": resolution.status,
        "department_approved_at": resolution.department_approved_at,
        "department_approved_by_user_id": resolution.department_approved_by_user_id,
        "department_review_note": resolution.department_review_note,
        "resolution_message": resolution.resolution_message,
        "citizen_feedback": resolution.citizen_feedback,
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
        User.is_active.is_(True),
        User.role == "officer",
    ).all()

    officers = [
        {
            "user_id": profile.user_id,
            "full_name": user.full_name,
            "email": user.email,
            "designation": profile.designation,
            "availability_status": profile.availability_status,
            "active_task_count": workload.get(profile.user_id, 0),
            "eligible_for_assignment": profile.availability_status == "available",
        }
        for profile, user in records
    ]
    officers.sort(key=lambda item: (
        not item["eligible_for_assignment"],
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
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role != "department_admin":
        raise HTTPException(status_code=403, detail="Only department admins can assign grievance work.")

    department_id = _department_id_for_admin(db, current_user)
    # Lock the grievance row so concurrent assignment requests are serialized.
    grievance = db.query(Grievance).filter(
        Grievance.id == grievance_id
    ).with_for_update().first()
    if not grievance:
        raise HTTPException(status_code=404, detail="Grievance not found.")
    if grievance.department_id != department_id:
        raise HTTPException(status_code=404, detail="Grievance not found in your department.")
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
        User.is_active.is_(True),
    ).first()
    if not officer or not officer_user:
        raise HTTPException(status_code=409, detail="This officer is not currently available for assignment.")

    resolution = db.query(Resolution).filter(
        Resolution.grievance_id == grievance.id
    ).with_for_update().first()
    if resolution and resolution.status in {
        "in_progress", "awaiting_department", "awaiting_citizen", "resolved"
    }:
        raise HTTPException(status_code=409, detail="Work has already started or completion is under review. This task cannot be reassigned.")

    previous_officer_id = resolution.assigned_officer_id if resolution else None
    if resolution is None:
        resolution = Resolution(
            grievance_id=grievance.id,
            assigned_officer_id=officer.user_id,
            assigned_by_user_id=current_user.id,
            status="assigned",
        )
        db.add(resolution)
    else:
        resolution.assigned_officer_id = officer.user_id
        resolution.assigned_by_user_id = current_user.id
        resolution.status = "assigned"

    grievance.assigned_officer_id = officer.user_id
    grievance.status = "assigned"

    if previous_officer_id and previous_officer_id != officer.user_id:
        _notify(db, previous_officer_id, grievance.id, "status", "Task reassigned",
                f"Grievance #{grievance.id} has been reassigned to another officer.")
    _notify(db, officer.user_id, grievance.id, "assignment", "New grievance assigned",
            f"You have been assigned grievance #{grievance.id}: {grievance.title}.")
    _notify_grievance_citizens(db, grievance, "assignment", "Officer assigned",
            f"An officer has been assigned to grievance #{grievance.id}.")
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="This grievance was assigned by another request. Refresh and try again.")
    db.refresh(resolution)
    return _resolution_payload(db, resolution)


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


@router.post("/grievances/{grievance_id}/start")
def start_resolution_work(
    grievance_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    grievance = _get_grievance(db, grievance_id)
    resolution = _get_resolution(db, grievance_id)
    _require_assigned_officer(current_user, grievance, resolution)
    if resolution.status != "assigned":
        raise HTTPException(status_code=409, detail="This task is not waiting to be started.")
    resolution.start_at = datetime.now(timezone.utc)
    resolution.status = "in_progress"
    grievance.status = "in_progress"
    _notify_grievance_citizens(db, grievance, "status", "Work started",
            f"The officer has started work on grievance #{grievance.id}.")
    _notify_department_admins(db, grievance.department_id, grievance.id, "status",
                              "Officer started work", f"Work has started on grievance #{grievance.id}.")
    db.commit()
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
):
    grievance = _get_grievance(db, grievance_id)
    resolution = _get_resolution(db, grievance_id)
    _require_assigned_officer(current_user, grievance, resolution)
    if resolution.status != "in_progress" or not resolution.start_at:
        raise HTTPException(status_code=409, detail="Start the task before submitting completion.")
    resolution.resolution_message = data.resolution_message.strip()
    resolution.completed_at = datetime.now(timezone.utc)
    resolution.completed_by_user_id = current_user.id
    resolution.status = "awaiting_department"
    grievance.status = "awaiting_department"
    _notify_grievance_citizens(db, grievance, "resolution", "Officer submitted completion evidence",
                               f"The officer submitted completion details for grievance #{grievance.id}. The department will review the proof before asking you to confirm.")
    _notify_department_admins(db, grievance.department_id, grievance.id, "resolution",
                              "Resolution evidence needs approval", f"Grievance #{grievance.id} is waiting for department review of the officer's completion evidence.")
    db.commit()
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
):
    if current_user.role != "department_admin":
        raise HTTPException(status_code=403, detail="Only the department admin can approve completion evidence.")
    department_id = _department_id_for_admin(db, current_user)
    grievance = _get_grievance(db, grievance_id)
    if grievance.department_id != department_id:
        raise HTTPException(status_code=404, detail="Grievance not found in your department.")
    resolution = _get_resolution(db, grievance_id)
    if resolution.status != "awaiting_department":
        raise HTTPException(status_code=409, detail="This resolution is not waiting for department approval.")
    resolution.department_approved_at = datetime.now(timezone.utc)
    resolution.department_approved_by_user_id = current_user.id
    resolution.department_review_note = data.review_note.strip() if data.review_note else None
    resolution.status = "awaiting_citizen"
    grievance.status = "awaiting_citizen"
    _notify_grievance_citizens(db, grievance, "resolution", "Resolution ready for your confirmation",
            f"The department approved the officer's completion evidence for grievance #{grievance.id}. Review the message and photos.")
    db.commit()
    db.refresh(resolution)
    return _resolution_payload(db, resolution)


@router.post("/grievances/{grievance_id}/confirm")
def confirm_resolution(
    grievance_id: int,
    data: ConfirmResolutionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role != "citizen":
        raise HTTPException(status_code=403, detail="Only a citizen linked to this grievance can confirm it.")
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
        raise HTTPException(status_code=409, detail="This grievance is not waiting for citizen confirmation.")
    resolution.status = "resolved"
    resolution.citizen_confirmed_at = datetime.now(timezone.utc)
    resolution.citizen_confirmed_by_user_id = current_user.id
    if data.feedback and data.feedback.strip():
        resolution.citizen_feedback = data.feedback.strip()
    grievance.status = "resolved"
    _notify_grievance_citizens(db, grievance, "resolution", "Grievance marked resolved",
                               f"A linked citizen confirmed resolution of grievance #{grievance.id}.")
    _notify(db, resolution.assigned_officer_id, grievance.id, "resolution", "Citizen confirmed resolution",
            f"The citizen confirmed that grievance #{grievance.id} is resolved.")
    _notify_department_admins(db, grievance.department_id, grievance.id, "resolution",
                              "Grievance resolved", f"The citizen confirmed resolution of grievance #{grievance.id}.")
    db.commit()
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
