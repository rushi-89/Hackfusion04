from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.models.audit_log import AuditLog
from app.models.policy_version import PolicyVersion, PolicyVersionCategory
from app.models.role_profiles import SystemAdmin
from app.models.user import User

router = APIRouter(prefix="/api/admin/policy-versions", tags=["Policy Configuration"])


def require_policy_admin(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> User:
    if current_user.role != "system_admin":
        raise HTTPException(status_code=403, detail="Only System Admin can manage policy versions.")
    profile = db.query(SystemAdmin).filter(SystemAdmin.user_id == current_user.id).first()
    if not profile:
        raise HTTPException(status_code=403, detail="System administrator profile is missing.")
    return current_user


def serialize_version(version: PolicyVersion, category_count: int) -> dict:
    return {
        "id": version.id,
        "version_code": version.version_code,
        "name": version.name,
        "description": version.description,
        "status": version.status,
        "change_summary": version.change_summary,
        "created_at": version.created_at,
        "activated_at": version.activated_at,
        "category_count": category_count,
    }


class CreatePolicyDraftRequest(BaseModel):
    version_code: str = Field(min_length=3, max_length=40, pattern=r"^[A-Za-z0-9._-]+$")
    name: str = Field(min_length=3, max_length=160)
    description: str | None = None
    change_summary: str | None = None


@router.get("")
def list_policy_versions(
    db: Session = Depends(get_db),
    admin: User = Depends(require_policy_admin),
):
    versions = db.query(PolicyVersion).order_by(PolicyVersion.created_at.desc()).all()
    result = []
    for version in versions:
        count = db.query(PolicyVersionCategory.id).filter(
            PolicyVersionCategory.policy_version_id == version.id
        ).count()
        result.append(serialize_version(version, count))
    return result


@router.get("/active")
def get_active_policy_version(
    db: Session = Depends(get_db),
    admin: User = Depends(require_policy_admin),
):
    version = db.query(PolicyVersion).filter(PolicyVersion.status == "active").first()
    if not version:
        raise HTTPException(status_code=503, detail="No active policy version is configured.")
    categories = db.query(PolicyVersionCategory).filter(
        PolicyVersionCategory.policy_version_id == version.id
    ).order_by(PolicyVersionCategory.category_code).all()
    return {
        **serialize_version(version, len(categories)),
        "categories": [
            {
                "category_code": item.category_code,
                "category": item.category,
                "subcategory": item.subcategory,
                "responsible_department_id": item.responsible_department_id,
                "responsible_department": item.responsible_department,
                "default_assignee": item.default_assignee,
                "sla_days": item.sla_days,
                "sensitive": item.sensitive,
                "identity_hiding": item.identity_hiding,
                "default_priority": item.default_priority,
                "auto_resolution_allowed": item.auto_resolution_allowed,
                "policy_note": item.policy_note,
            }
            for item in categories
        ],
    }


@router.post("", status_code=201)
def create_policy_draft(
    payload: CreatePolicyDraftRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(require_policy_admin),
):
    if db.query(PolicyVersion.id).filter(
        PolicyVersion.version_code == payload.version_code.strip()
    ).first():
        raise HTTPException(status_code=409, detail="That policy version code already exists.")

    active = db.query(PolicyVersion).filter(PolicyVersion.status == "active").first()
    if not active:
        raise HTTPException(status_code=503, detail="Cannot create a draft without an active baseline policy.")

    try:
        draft = PolicyVersion(
            version_code=payload.version_code.strip(),
            name=payload.name.strip(),
            description=payload.description,
            change_summary=payload.change_summary,
            status="draft",
            created_by_user_id=admin.id,
        )
        db.add(draft)
        db.flush()

        active_categories = db.query(PolicyVersionCategory).filter(
            PolicyVersionCategory.policy_version_id == active.id
        ).all()
        for item in active_categories:
            db.add(PolicyVersionCategory(
                policy_version_id=draft.id,
                category_code=item.category_code,
                category=item.category,
                subcategory=item.subcategory,
                responsible_department_id=item.responsible_department_id,
                responsible_department=item.responsible_department,
                default_assignee=item.default_assignee,
                sla_days=item.sla_days,
                sensitive=item.sensitive,
                identity_hiding=item.identity_hiding,
                default_priority=item.default_priority,
                auto_resolution_allowed=item.auto_resolution_allowed,
                policy_note=item.policy_note,
            ))

        db.add(AuditLog(
            actor_user_id=admin.id,
            action="POLICY_DRAFT_CREATED",
            details={
                "policy_version_id": draft.id,
                "version_code": draft.version_code,
                "cloned_from_policy_version_id": active.id,
                "category_count": len(active_categories),
            },
        ))
        db.commit()
        db.refresh(draft)
        return serialize_version(draft, len(active_categories))
    except Exception:
        db.rollback()
        raise


@router.post("/{policy_version_id}/activate")
def activate_policy_version(
    policy_version_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_policy_admin),
):
    draft = db.query(PolicyVersion).filter(
        PolicyVersion.id == policy_version_id
    ).with_for_update().first()
    if not draft:
        raise HTTPException(status_code=404, detail="Policy version not found.")
    if draft.status != "draft":
        raise HTTPException(status_code=409, detail="Only a draft policy version can be activated.")

    category_rows = db.query(PolicyVersionCategory).filter(
        PolicyVersionCategory.policy_version_id == draft.id
    ).all()
    if not category_rows:
        raise HTTPException(status_code=422, detail="A policy must contain category rules before activation.")

    from app.models.grievance_category import GrievanceCategory
    active_category_codes = {
        row[0] for row in db.query(GrievanceCategory.category_code).all()
    }
    snapshot_codes = {item.category_code for item in category_rows}
    missing = sorted(active_category_codes - snapshot_codes)
    if missing:
        raise HTTPException(
            status_code=422,
            detail={"message": "Policy is missing category rules from the official category master.", "category_codes": missing},
        )

    now = datetime.now(timezone.utc)
    previous = db.query(PolicyVersion).filter(
        PolicyVersion.status == "active"
    ).with_for_update().first()
    if previous:
        previous.status = "archived"

    draft.status = "active"
    draft.activated_by_user_id = admin.id
    draft.activated_at = now
    db.add(AuditLog(
        actor_user_id=admin.id,
        action="POLICY_VERSION_ACTIVATED",
        details={
            "policy_version_id": draft.id,
            "version_code": draft.version_code,
            "previous_policy_version_id": previous.id if previous else None,
            "category_count": len(category_rows),
            "activated_at": now.isoformat(),
        },
    ))
    db.commit()
    return {
        "success": True,
        "active_policy_version_id": draft.id,
        "version_code": draft.version_code,
        "previous_policy_version_id": previous.id if previous else None,
    }


class UpdatePolicyCategoryRequest(BaseModel):
    category: str | None = Field(default=None, min_length=1, max_length=150)
    subcategory: str | None = Field(default=None, min_length=1, max_length=200)
    responsible_department_id: int | None = Field(default=None, gt=0)
    responsible_department: str | None = Field(default=None, min_length=1, max_length=150)
    default_assignee: str | None = Field(default=None, max_length=200)
    sla_days: int | None = Field(default=None, gt=0)
    sensitive: bool | None = None
    identity_hiding: bool | None = None
    default_priority: str | None = Field(default=None, pattern="^(low|medium|high|urgent|critical)$")
    auto_resolution_allowed: bool | None = None
    policy_note: str | None = None


@router.patch("/{policy_version_id}/categories/{category_code}")
def update_policy_category(
    policy_version_id: int,
    category_code: str,
    payload: UpdatePolicyCategoryRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(require_policy_admin),
):
    version = db.query(PolicyVersion).filter(
        PolicyVersion.id == policy_version_id
    ).first()
    if not version:
        raise HTTPException(status_code=404, detail="Policy version not found.")
    if version.status != "draft":
        raise HTTPException(status_code=409, detail="Only draft policy versions can be edited.")

    category = db.query(PolicyVersionCategory).filter(
        PolicyVersionCategory.policy_version_id == policy_version_id,
        PolicyVersionCategory.category_code == category_code.strip().upper(),
    ).with_for_update().first()
    if not category:
        raise HTTPException(status_code=404, detail="Category is not included in this policy version.")

    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=422, detail="Provide at least one policy field to update.")

    if changes.get("sensitive") is True:
        changes["auto_resolution_allowed"] = False
    if changes.get("identity_hiding") is True:
        changes["auto_resolution_allowed"] = False

    for field, value in changes.items():
        setattr(category, field, value)

    # Privacy and safety are fail-closed even when fields are edited separately.
    if category.sensitive or category.identity_hiding:
        category.auto_resolution_allowed = False

    db.add(AuditLog(
        actor_user_id=admin.id,
        action="POLICY_CATEGORY_UPDATED",
        details={
            "policy_version_id": policy_version_id,
            "version_code": version.version_code,
            "category_code": category.category_code,
            "changed_fields": sorted(changes.keys()),
        },
    ))
    db.commit()
    db.refresh(category)
    return {
        "success": True,
        "policy_version_id": policy_version_id,
        "category_code": category.category_code,
        "category": category.category,
        "subcategory": category.subcategory,
        "responsible_department_id": category.responsible_department_id,
        "responsible_department": category.responsible_department,
        "default_assignee": category.default_assignee,
        "sla_days": category.sla_days,
        "sensitive": category.sensitive,
        "identity_hiding": category.identity_hiding,
        "default_priority": category.default_priority,
        "auto_resolution_allowed": category.auto_resolution_allowed,
        "policy_note": category.policy_note,
    }
