from datetime import datetime, timezone, timedelta
import hashlib
import json
import math
import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.models.audit_log import AuditLog
from app.models.policy_version import PolicyVersion, PolicyVersionCategory, PolicyFormField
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

        active_form_fields = db.query(PolicyFormField).filter(
            PolicyFormField.policy_version_id == active.id
        ).all()
        for item in active_form_fields:
            db.add(PolicyFormField(
                policy_version_id=draft.id,
                category_code=item.category_code,
                field_key=item.field_key,
                label=item.label,
                field_type=item.field_type,
                placeholder=item.placeholder,
                helper_text=item.helper_text,
                is_required=item.is_required,
                validation_config=item.validation_config,
                options=item.options,
                display_order=item.display_order,
                is_active=item.is_active,
            ))

        db.add(AuditLog(
            actor_user_id=admin.id,
            action="POLICY_DRAFT_CREATED",
            details={
                "policy_version_id": draft.id,
                "version_code": draft.version_code,
                "cloned_from_policy_version_id": active.id,
                "category_count": len(active_categories),
                "form_field_count": len(active_form_fields),
            },
        ))
        db.commit()
        db.refresh(draft)
        return serialize_version(draft, len(active_categories))
    except Exception:
        db.rollback()
        raise


class ActivatePolicyVersionRequest(BaseModel):
    preview_fingerprint: str = Field(min_length=64, max_length=64, pattern=r"^[a-f0-9]{64}$")


def build_policy_activation_fingerprint(db: Session, active_id: int, draft_id: int) -> str:
    """Hash every policy field that can affect the activation impact preview."""
    category_attributes = (
        "category_code", "category", "subcategory", "responsible_department_id",
        "responsible_department", "default_assignee", "sla_days", "sensitive",
        "identity_hiding", "default_priority", "auto_resolution_allowed", "policy_note",
    )
    field_attributes = (
        "category_code", "field_key", "label", "field_type", "placeholder",
        "helper_text", "is_required", "validation_config", "options",
        "display_order", "is_active",
    )

    def snapshot(model, version_id, attributes, order_by):
        rows = db.query(model).filter(
            model.policy_version_id == version_id
        ).order_by(*order_by).all()
        return [
            {attribute: getattr(row, attribute) for attribute in attributes}
            for row in rows
        ]

    payload = {
        "active_policy_id": active_id,
        "draft_policy_id": draft_id,
        "active_categories": snapshot(
            PolicyVersionCategory, active_id, category_attributes,
            (PolicyVersionCategory.category_code, PolicyVersionCategory.id),
        ),
        "draft_categories": snapshot(
            PolicyVersionCategory, draft_id, category_attributes,
            (PolicyVersionCategory.category_code, PolicyVersionCategory.id),
        ),
        "active_form_fields": snapshot(
            PolicyFormField, active_id, field_attributes,
            (PolicyFormField.category_code, PolicyFormField.field_key, PolicyFormField.id),
        ),
        "draft_form_fields": snapshot(
            PolicyFormField, draft_id, field_attributes,
            (PolicyFormField.category_code, PolicyFormField.field_key, PolicyFormField.id),
        ),
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@router.get("/{policy_version_id}/activation-preview")
def preview_policy_activation(
    policy_version_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_policy_admin),
):
    """Compare a draft with the current active policy without changing either."""
    draft = db.query(PolicyVersion).filter(
        PolicyVersion.id == policy_version_id
    ).first()
    if not draft:
        raise HTTPException(status_code=404, detail="Policy version not found.")
    if draft.status != "draft":
        raise HTTPException(status_code=409, detail="Only a draft policy can be previewed for activation.")

    active = db.query(PolicyVersion).filter(PolicyVersion.status == "active").first()
    if not active:
        raise HTTPException(status_code=503, detail="No active policy version is available for comparison.")

    def category_snapshot(version_id):
        rows = db.query(PolicyVersionCategory).filter(
            PolicyVersionCategory.policy_version_id == version_id
        ).all()
        return {row.category_code: row for row in rows}

    def field_snapshot(version_id):
        rows = db.query(PolicyFormField).filter(
            PolicyFormField.policy_version_id == version_id
        ).all()
        return {
            (row.category_code or "*", row.field_key): row
            for row in rows
        }

    old_categories = category_snapshot(active.id)
    new_categories = category_snapshot(draft.id)
    added_categories = sorted(set(new_categories) - set(old_categories))
    removed_categories = sorted(set(old_categories) - set(new_categories))
    changed_categories = []
    category_attributes = (
        "category", "subcategory", "responsible_department_id",
        "responsible_department", "default_assignee", "sla_days",
        "sensitive", "identity_hiding", "default_priority",
        "auto_resolution_allowed", "policy_note",
    )
    for code in sorted(set(old_categories) & set(new_categories)):
        before, after = old_categories[code], new_categories[code]
        changes = {
            key: {"from": getattr(before, key), "to": getattr(after, key)}
            for key in category_attributes
            if getattr(before, key) != getattr(after, key)
        }
        if changes:
            changed_categories.append({"category_code": code, "changes": changes})

    old_fields = field_snapshot(active.id)
    new_fields = field_snapshot(draft.id)
    added_fields = []
    removed_fields = []
    changed_fields = []
    field_attributes = (
        "label", "field_type", "placeholder", "helper_text",
        "is_required", "validation_config", "options",
        "display_order", "is_active",
    )
    for key in sorted(set(new_fields) - set(old_fields)):
        row = new_fields[key]
        added_fields.append({"category_code": row.category_code, "field_key": row.field_key, "label": row.label})
    for key in sorted(set(old_fields) - set(new_fields)):
        row = old_fields[key]
        removed_fields.append({"category_code": row.category_code, "field_key": row.field_key, "label": row.label})
    for key in sorted(set(old_fields) & set(new_fields)):
        before, after = old_fields[key], new_fields[key]
        changes = {
            attr: {"from": getattr(before, attr), "to": getattr(after, attr)}
            for attr in field_attributes
            if getattr(before, attr) != getattr(after, attr)
        }
        if changes:
            changed_fields.append({
                "category_code": after.category_code,
                "field_key": after.field_key,
                "label": after.label,
                "changes": changes,
            })

    from app.models.grievance import Grievance
    active_policy_grievances = db.query(Grievance).filter(
        Grievance.policy_version_id == active.id
    )
    affected_grievance_count = active_policy_grievances.count()
    grievances_with_sla_snapshot = active_policy_grievances.filter(
        Grievance.sla_days_snapshot.isnot(None)
    ).count()
    grievances_with_due_date = active_policy_grievances.filter(
        Grievance.sla_due_at.isnot(None)
    ).count()
    grievances_without_sla_snapshot = affected_grievance_count - grievances_with_sla_snapshot

    return {
        "draft": {"id": draft.id, "version_code": draft.version_code, "name": draft.name},
        "preview_fingerprint": build_policy_activation_fingerprint(db, active.id, draft.id),
        "current_active": {"id": active.id, "version_code": active.version_code, "name": active.name},
        "category_changes": {
            "added": added_categories,
            "removed": removed_categories,
            "modified": changed_categories,
        },
        "form_field_changes": {
            "added": added_fields,
            "removed": removed_fields,
            "modified": changed_fields,
        },
        "existing_grievances": {
            "count_using_current_policy": affected_grievance_count,
            "sla_snapshot": {
                "with_sla_days_snapshot": grievances_with_sla_snapshot,
                "with_sla_due_date": grievances_with_due_date,
                "without_sla_snapshot": grievances_without_sla_snapshot,
                "behavior": "Activation does not recalculate or overwrite existing grievance SLA snapshots or due dates. Any future recalculation must be a separate, explicitly authorized and audited operation.",
            },
            "behavior": "Existing grievances retain their stored policy_version_id and form snapshot; activating this draft affects new submissions only.",
        },
        "activation_effect": "No data is changed by this preview. Activation switches the active policy for new submissions; historical grievances remain linked to their original policy version.",
    }



class SLARecalculationRequest(BaseModel):
    preview_fingerprint: str = Field(min_length=64, max_length=64, pattern=r"^[a-f0-9]{64}$")
    confirm: bool


def _sla_recalculation_candidates(db: Session, policy_version_id: int):
    from app.models.grievance import Grievance

    policy_categories = db.query(PolicyVersionCategory).filter(
        PolicyVersionCategory.policy_version_id == policy_version_id
    ).all()
    sla_by_category = {row.category_code: int(row.sla_days) for row in policy_categories}
    if not sla_by_category:
        raise HTTPException(status_code=422, detail="The selected policy has no category SLA rules.")

    terminal_statuses = {"resolved", "completed", "closed", "rejected", "cancelled", "withdrawn"}
    rows = db.query(Grievance).filter(
        Grievance.category_code.in_(list(sla_by_category.keys())),
        (Grievance.policy_version_id.is_(None))
        | (Grievance.policy_version_id != policy_version_id),
    ).order_by(Grievance.id).all()
    eligible = [
        row for row in rows
        if (row.status or "").strip().lower() not in terminal_statuses
        and row.created_at is not None
    ]
    excluded_terminal = sum(
        1 for row in rows if (row.status or "").strip().lower() in terminal_statuses
    )
    excluded_missing_created_at = sum(1 for row in rows if row.created_at is None)
    return eligible, sla_by_category, {
        "matched_grievances": len(rows),
        "eligible_open_grievances": len(eligible),
        "excluded_terminal_grievances": excluded_terminal,
        "excluded_missing_created_at": excluded_missing_created_at,
    }


def _build_sla_recalculation_fingerprint(policy_version_id: int, eligible, sla_by_category) -> str:
    snapshot = {
        "target_policy_version_id": policy_version_id,
        "sla_by_category": sla_by_category,
        "grievances": [
            {
                "id": row.id,
                "category_code": row.category_code,
                "status": row.status,
                "created_at": row.created_at.isoformat() if row.created_at else None,
                "old_sla_days": row.sla_days_snapshot,
                "old_sla_due_at": row.sla_due_at.isoformat() if row.sla_due_at else None,
                "policy_version_id": row.policy_version_id,
            }
            for row in eligible
        ],
    }
    canonical = json.dumps(snapshot, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@router.get("/{policy_version_id}/sla-recalculation-preview")
def preview_sla_recalculation(
    policy_version_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_policy_admin),
):
    """Preview applying this policy's category SLAs to eligible existing grievances."""
    target = db.query(PolicyVersion).filter(PolicyVersion.id == policy_version_id).first()
    if not target:
        raise HTTPException(status_code=404, detail="Policy version not found.")
    if target.status not in {"active", "draft"}:
        raise HTTPException(status_code=409, detail="Only an active or draft policy can be used for SLA recalculation.")

    eligible, sla_by_category, counts = _sla_recalculation_candidates(db, target.id)
    changes = []
    for row in eligible:
        new_days = sla_by_category.get(row.category_code)
        if new_days is None:
            continue
        new_due_at = row.created_at + timedelta(days=new_days)
        if row.sla_days_snapshot != new_days or row.sla_due_at != new_due_at:
            changes.append({
                "grievance_id": row.id,
                "category_code": row.category_code,
                "status": row.status,
                "old_sla_days": row.sla_days_snapshot,
                "new_sla_days": new_days,
                "old_due_at": row.sla_due_at.isoformat() if row.sla_due_at else None,
                "new_due_at": new_due_at.isoformat(),
                "original_policy_version_id": row.policy_version_id,
                "sla_policy_version_id": target.id,
            })
    return {
        "policy": {"id": target.id, "version_code": target.version_code, "name": target.name},
        "counts": {
            **counts,
            "actual_changes": len(changes),
            "unchanged_grievances": counts["eligible_open_grievances"] - len(changes),
        },
        "changes": changes,
        "preview_fingerprint": _build_sla_recalculation_fingerprint(target.id, eligible, sla_by_category),
        "safety": {
            "terminal_cases_excluded": True,
            "requires_explicit_confirmation": True,
            "audit_before_after": True,
            "task_deadlines_changed": False,
            "note": "This operation updates only parent grievance SLA snapshots and due dates. Department task deadlines are not changed.",
        },
    }


@router.post("/{policy_version_id}/sla-recalculate")
def recalculate_existing_grievance_slas(
    policy_version_id: int,
    payload: SLARecalculationRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(require_policy_admin),
):
    """Explicitly recalculate eligible open grievance SLA snapshots under a policy."""
    if payload.confirm is not True:
        raise HTTPException(status_code=422, detail="Explicit confirmation is required to recalculate existing grievance SLAs.")
    target = db.query(PolicyVersion).filter(
        PolicyVersion.id == policy_version_id
    ).with_for_update().first()
    if not target:
        raise HTTPException(status_code=404, detail="Policy version not found.")
    if target.status != "active":
        raise HTTPException(status_code=409, detail="Only the currently active policy can be applied to existing grievance SLAs. Activate a draft first, then generate a fresh preview.")

    try:
        eligible, sla_by_category, counts = _sla_recalculation_candidates(db, target.id)
        eligible_ids = [row.id for row in eligible]
        if eligible_ids:
            from app.models.grievance import Grievance
            eligible = db.query(Grievance).filter(
                Grievance.id.in_(eligible_ids)
            ).with_for_update().order_by(Grievance.id).all()
            # Recompute after acquiring row locks to prevent applying a stale preview.
            eligible = [
                row for row in eligible
                if (row.status or "").strip().lower() not in
                {"resolved", "completed", "closed", "rejected", "cancelled", "withdrawn"}
                and row.created_at is not None
                and row.category_code in sla_by_category
                and row.policy_version_id != target.id
            ]
        current_fingerprint = _build_sla_recalculation_fingerprint(target.id, eligible, sla_by_category)
        if current_fingerprint != payload.preview_fingerprint:
            raise HTTPException(
                status_code=409,
                detail="Eligible grievances or SLA rules changed after preview. Generate and review a fresh preview.",
            )

        changed = 0
        audit_rows = []
        for grievance in eligible:
            new_days = sla_by_category[grievance.category_code]
            new_due_at = grievance.created_at + timedelta(days=new_days)
            if grievance.sla_days_snapshot == new_days and grievance.sla_due_at == new_due_at:
                continue
            audit_rows.append(AuditLog(
                grievance_id=grievance.id,
                actor_user_id=admin.id,
                action="GRIEVANCE_SLA_RECALCULATED",
                details={
                    "sla_policy_version_id": target.id,
                    "sla_policy_version_code": target.version_code,
                    "original_policy_version_id": grievance.policy_version_id,
                    "old_sla_days": grievance.sla_days_snapshot,
                    "new_sla_days": new_days,
                    "old_sla_due_at": grievance.sla_due_at.isoformat() if grievance.sla_due_at else None,
                    "new_sla_due_at": new_due_at.isoformat(),
                    "reason": "Explicit System Admin SLA recalculation",
                },
            ))
            # Keep submission-time policy provenance immutable. This operation
            # recalculates only the SLA snapshot using the selected policy.
            grievance.sla_days_snapshot = new_days
            grievance.sla_due_at = new_due_at
            changed += 1

        if audit_rows:
            db.add_all(audit_rows)
        db.add(AuditLog(
            actor_user_id=admin.id,
            action="POLICY_SLA_RECALCULATION_COMPLETED",
            details={
                "policy_version_id": target.id,
                "policy_version_code": target.version_code,
                "eligible_grievances": len(eligible),
                "updated_grievances": changed,
                "unchanged_grievances": len(eligible) - changed,
                "excluded_terminal_grievances": counts["excluded_terminal_grievances"],
                "task_deadlines_changed": False,
            },
        ))
        db.commit()
        return {
            "success": True,
            "policy_version_id": target.id,
            "eligible_grievances": len(eligible),
            "updated_grievances": changed,
            "unchanged_grievances": len(eligible) - changed,
            "message": "Existing grievance SLA snapshots were recalculated and audit records were written.",
        }
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise


@router.post("/{policy_version_id}/activate")
def activate_policy_version(
    policy_version_id: int,
    payload: ActivatePolicyVersionRequest,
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

    previous = db.query(PolicyVersion).filter(
        PolicyVersion.status == "active"
    ).with_for_update().first()
    if not previous:
        raise HTTPException(status_code=503, detail="No active policy version is available.")

    current_fingerprint = build_policy_activation_fingerprint(db, previous.id, draft.id)
    if current_fingerprint != payload.preview_fingerprint:
        raise HTTPException(
            status_code=409,
            detail="Policy changed after the impact preview was generated. Generate a new preview and review it before activation.",
        )

    category_rows = db.query(PolicyVersionCategory).filter(
        PolicyVersionCategory.policy_version_id == draft.id
    ).all()
    if not category_rows:
        raise HTTPException(status_code=422, detail="A policy must contain category rules before activation.")

    from app.models.grievance_category import GrievanceCategory
    active_category_codes = {
        row[0] for row in db.query(GrievanceCategory.category_code).all()
    }
    category_code_list = [item.category_code for item in category_rows]
    snapshot_codes = set(category_code_list)
    duplicate_codes = sorted({
        code for code in category_code_list if category_code_list.count(code) > 1
    })
    if duplicate_codes:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "Policy contains duplicate category rules.",
                "category_codes": duplicate_codes,
            },
        )

    unknown_codes = sorted(snapshot_codes - active_category_codes)
    if unknown_codes:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "Policy contains categories that are not in the official category master.",
                "category_codes": unknown_codes,
            },
        )

    missing = sorted(active_category_codes - snapshot_codes)
    if missing:
        raise HTTPException(
            status_code=422,
            detail={"message": "Policy is missing category rules from the official category master.", "category_codes": missing},
        )

    unsafe_categories = sorted(
        item.category_code
        for item in category_rows
        if (item.sensitive or item.identity_hiding) and item.auto_resolution_allowed
    )
    if unsafe_categories:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "Sensitive or identity-protected categories cannot allow automatic resolution.",
                "category_codes": unsafe_categories,
            },
        )

    form_fields = db.query(PolicyFormField).filter(
        PolicyFormField.policy_version_id == draft.id,
        PolicyFormField.is_active.is_(True),
    ).all()
    category_codes = {item.category_code for item in category_rows}
    seen_form_scopes: dict[str, list[str | None]] = {}
    conflicting_form_keys = set()
    for item in form_fields:
        prior_scopes = seen_form_scopes.setdefault(item.field_key, [])
        if any(
            prior_scope is None
            or item.category_code is None
            or prior_scope == item.category_code
            for prior_scope in prior_scopes
        ):
            conflicting_form_keys.add(item.field_key)
        prior_scopes.append(item.category_code)
    if conflicting_form_keys:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "Active policy form fields have duplicate keys in overlapping category scopes.",
                "field_keys": sorted(conflicting_form_keys),
            },
        )

    for item in form_fields:
        if item.category_code and item.category_code not in category_codes:
            raise HTTPException(
                status_code=422,
                detail=f"Active form field '{item.field_key}' references a category missing from this policy.",
            )
        try:
            validate_form_field_configuration(
                item.field_type, item.validation_config, item.options
            )
        except HTTPException as exc:
            raise HTTPException(
                status_code=422,
                detail={
                    "message": "Policy contains an invalid active form field.",
                    "field_key": item.field_key,
                    "reason": exc.detail,
                },
            )

    now = datetime.now(timezone.utc)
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
            "active_form_field_count": len(form_fields),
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
    ).with_for_update().first()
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

    # These snapshot columns are non-nullable. PATCH must not turn an
    # omitted field into an explicit NULL that fails later at database commit.
    required_values = {
        "category", "subcategory", "responsible_department_id",
        "responsible_department", "sla_days", "default_priority",
    }
    null_required = sorted(
        field for field in required_values
        if field in changes and changes[field] is None
    )
    if null_required:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "These policy fields cannot be cleared.",
                "fields": null_required,
            },
        )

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


class PolicyFormFieldRequest(BaseModel):
    category_code: str | None = Field(default=None, max_length=20)
    field_key: str = Field(min_length=2, max_length=80, pattern=r"^[a-z][a-z0-9_]*$")
    label: str = Field(min_length=1, max_length=160)
    field_type: str = Field(pattern="^(text|textarea|number|date|select|multiselect|checkbox)$")
    placeholder: str | None = Field(default=None, max_length=255)
    helper_text: str | None = None
    is_required: bool = False
    validation_config: dict | None = None
    options: list | None = None
    display_order: int = Field(default=0, ge=0)
    is_active: bool = True


def validate_form_field_configuration(
    field_type: str,
    validation_config: dict | None,
    options: list | None,
) -> tuple[dict | None, list | None]:
    """Validate the supported, type-specific citizen form constraints."""
    config = {} if validation_config is None else validation_config
    if not isinstance(config, dict):
        raise HTTPException(status_code=422, detail="Validation rules must be a JSON object.")

    allowed_by_type = {
        "text": {"min_length", "max_length", "pattern"},
        "textarea": {"min_length", "max_length"},
        "number": {"min", "max"},
        "date": set(),
        "select": set(),
        "multiselect": set(),
        "checkbox": set(),
    }
    if field_type == "file":
        raise HTTPException(
            status_code=422,
            detail="File fields are not supported in policy forms yet. Use the grievance evidence upload workflow instead.",
        )
    if field_type not in allowed_by_type:
        raise HTTPException(status_code=422, detail="Unsupported policy form field type.")
    allowed = allowed_by_type[field_type]
    unknown = sorted(set(config) - allowed)
    if unknown:
        raise HTTPException(
            status_code=422,
            detail={"message": "Unsupported validation rule for this field type.", "keys": unknown},
        )

    normalized = dict(config)
    for key in ("min_length", "max_length", "max_size_mb"):
        if key in normalized:
            value = normalized[key]
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise HTTPException(status_code=422, detail=f"{key} must be a non-negative integer.")
    if "min" in normalized or "max" in normalized:
        for key in ("min", "max"):
            if key in normalized and (
                isinstance(normalized[key], bool)
                or not isinstance(normalized[key], (int, float))
                or not math.isfinite(normalized[key])
            ):
                raise HTTPException(status_code=422, detail=f"{key} must be a finite number.")
        if "min" in normalized and "max" in normalized and normalized["min"] > normalized["max"]:
            raise HTTPException(status_code=422, detail="Minimum value cannot exceed maximum value.")
    if "min_length" in normalized and "max_length" in normalized and normalized["min_length"] > normalized["max_length"]:
        raise HTTPException(status_code=422, detail="Minimum length cannot exceed maximum length.")
    if "pattern" in normalized:
        pattern = normalized["pattern"]
        if not isinstance(pattern, str) or len(pattern) > 200:
            raise HTTPException(status_code=422, detail="Pattern must be a string of at most 200 characters.")
        # Citizen-provided values are checked on every submission. Keep policy
        # patterns in a deliberately small, linear-time subset: grouping,
        # alternation, backreferences and lookarounds can create catastrophic
        # backtracking in Python's standard regular-expression engine.
        if any(token in pattern for token in ("(", ")", "|")) or re.search(r"\\[1-9]", pattern):
            raise HTTPException(
                status_code=422,
                detail="Pattern uses unsupported grouping, alternation, or backreference syntax.",
            )
        if re.search(r"(?:\\*|\\+|\\?|\\{\\d+(?:,\\d*)?\\}){2}", pattern):
            raise HTTPException(status_code=422, detail="Nested or repeated quantifiers are not supported.")
        try:
            re.compile(pattern)
        except re.error:
            raise HTTPException(status_code=422, detail="Validation pattern is not a valid regular expression.")
    if "allowed_extensions" in normalized:
        extensions = normalized["allowed_extensions"]
        if not isinstance(extensions, list) or any(
            not isinstance(value, str)
            or not re.fullmatch(r"[a-z0-9]{1,10}", value.strip().lower())
            for value in extensions
        ):
            raise HTTPException(status_code=422, detail="Allowed extensions must be a list of simple file extensions.")
        normalized["allowed_extensions"] = sorted({value.strip().lower() for value in extensions})

    normalized_options = options
    if field_type in {"select", "multiselect"}:
        if not isinstance(options, list) or not options:
            raise HTTPException(status_code=422, detail="Select fields must define at least one option.")
        if any(not isinstance(item, str) or not item.strip() or len(item) > 160 for item in options):
            raise HTTPException(status_code=422, detail="Each option must be a non-empty string of at most 160 characters.")
        cleaned = [item.strip() for item in options]
        if len({item.casefold() for item in cleaned}) != len(cleaned):
            raise HTTPException(status_code=422, detail="Select options must be unique.")
        normalized_options = cleaned
    else:
        normalized_options = None

    return (normalized or None), normalized_options


def ensure_form_field_scope_is_unique(
    db: Session,
    policy_version_id: int,
    field_key: str,
    category_code: str | None,
    exclude_field_id: int | None = None,
) -> None:
    """Prevent two simultaneously visible fields from sharing one payload key."""
    query = db.query(PolicyFormField).filter(
        PolicyFormField.policy_version_id == policy_version_id,
        PolicyFormField.field_key == field_key,
    )
    if exclude_field_id is not None:
        query = query.filter(PolicyFormField.id != exclude_field_id)

    for existing in query.all():
        # A global field is visible for every category. Category-specific
        # fields overlap only when they belong to the same category.
        if (
            existing.category_code is None
            or category_code is None
            or existing.category_code == category_code
        ):
            raise HTTPException(
                status_code=409,
                detail={
                    "message": "A field with this key already exists in an overlapping policy form scope.",
                    "field_key": field_key,
                },
            )


def serialize_form_field(item: PolicyFormField) -> dict:
    return {
        "id": item.id,
        "policy_version_id": item.policy_version_id,
        "category_code": item.category_code,
        "field_key": item.field_key,
        "label": item.label,
        "field_type": item.field_type,
        "placeholder": item.placeholder,
        "helper_text": item.helper_text,
        "is_required": item.is_required,
        "validation_config": item.validation_config,
        "options": item.options,
        "display_order": item.display_order,
        "is_active": item.is_active,
    }


@router.get("/active-form-fields")
def get_active_policy_form_fields(
    category_code: str | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    active = db.query(PolicyVersion).filter(PolicyVersion.status == "active").first()
    if not active:
        raise HTTPException(status_code=503, detail="No active policy version is configured.")
    query = db.query(PolicyFormField).filter(
        PolicyFormField.policy_version_id == active.id,
        PolicyFormField.is_active.is_(True),
    )
    if category_code:
        query = query.filter(
            (PolicyFormField.category_code.is_(None))
            | (PolicyFormField.category_code == category_code.strip().upper())
        )
    else:
        query = query.filter(PolicyFormField.category_code.is_(None))
    fields = query.order_by(PolicyFormField.display_order, PolicyFormField.id).all()
    return {
        "policy_version_id": active.id,
        "version_code": active.version_code,
        "fields": [serialize_form_field(item) for item in fields],
    }


@router.get("/{policy_version_id}/form-fields")
def list_policy_form_fields(
    policy_version_id: int,
    category_code: str | None = None,
    db: Session = Depends(get_db),
    admin: User = Depends(require_policy_admin),
):
    version = db.query(PolicyVersion).filter(PolicyVersion.id == policy_version_id).first()
    if not version:
        raise HTTPException(status_code=404, detail="Policy version not found.")
    query = db.query(PolicyFormField).filter(PolicyFormField.policy_version_id == version.id)
    if category_code:
        query = query.filter(
            (PolicyFormField.category_code.is_(None))
            | (PolicyFormField.category_code == category_code.strip().upper())
        )
    return [serialize_form_field(item) for item in query.order_by(
        PolicyFormField.display_order, PolicyFormField.id
    ).all()]


@router.post("/{policy_version_id}/form-fields", status_code=201)
def create_policy_form_field(
    policy_version_id: int,
    payload: PolicyFormFieldRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(require_policy_admin),
):
    version = db.query(PolicyVersion).filter(
        PolicyVersion.id == policy_version_id
    ).with_for_update().first()
    if not version:
        raise HTTPException(status_code=404, detail="Policy version not found.")
    if version.status != "draft":
        raise HTTPException(status_code=409, detail="Only draft policy versions can be edited.")
    validation_config, options = validate_form_field_configuration(
        payload.field_type, payload.validation_config, payload.options
    )
    if payload.category_code:
        category = db.query(PolicyVersionCategory.id).filter(
            PolicyVersionCategory.policy_version_id == version.id,
            PolicyVersionCategory.category_code == payload.category_code.strip().upper(),
        ).first()
        if not category:
            raise HTTPException(status_code=422, detail="Category does not belong to this policy version.")
    normalized_category_code = payload.category_code.strip().upper() if payload.category_code else None
    ensure_form_field_scope_is_unique(
        db, version.id, payload.field_key, normalized_category_code
    )
    field = PolicyFormField(
        policy_version_id=version.id,
        **{**payload.model_dump(), "category_code": normalized_category_code,
           "validation_config": validation_config, "options": options},
    )
    db.add(field)
    db.add(AuditLog(
        actor_user_id=admin.id,
        action="POLICY_FORM_FIELD_CREATED",
        details={"policy_version_id": version.id, "field_key": payload.field_key, "category_code": payload.category_code},
    ))
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise HTTPException(status_code=409, detail="A field with this key already exists in the selected policy scope.")
    db.refresh(field)
    return serialize_form_field(field)


class UpdatePolicyFormFieldRequest(BaseModel):
    category_code: str | None = Field(default=None, max_length=20)
    field_key: str | None = Field(default=None, min_length=2, max_length=80, pattern=r"^[a-z][a-z0-9_]*$")
    label: str | None = Field(default=None, min_length=1, max_length=160)
    field_type: str | None = Field(default=None, pattern="^(text|textarea|number|date|select|multiselect|checkbox)$")
    placeholder: str | None = Field(default=None, max_length=255)
    helper_text: str | None = None
    is_required: bool | None = None
    validation_config: dict | None = None
    options: list | None = None
    display_order: int | None = Field(default=None, ge=0)
    is_active: bool | None = None


@router.patch("/{policy_version_id}/form-fields/{field_id}")
def update_policy_form_field(
    policy_version_id: int,
    field_id: int,
    payload: UpdatePolicyFormFieldRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(require_policy_admin),
):
    version = db.query(PolicyVersion).filter(
        PolicyVersion.id == policy_version_id
    ).with_for_update().first()
    if not version:
        raise HTTPException(status_code=404, detail="Policy version not found.")
    if version.status != "draft":
        raise HTTPException(status_code=409, detail="Only draft policy versions can be edited.")
    field = db.query(PolicyFormField).filter(
        PolicyFormField.id == field_id,
        PolicyFormField.policy_version_id == version.id,
    ).with_for_update().first()
    if not field:
        raise HTTPException(status_code=404, detail="Form field not found.")

    values = payload.model_dump(exclude_unset=True)
    if not values:
        raise HTTPException(status_code=422, detail="Provide at least one field to update.")

    if "category_code" in values:
        values["category_code"] = values["category_code"].strip().upper() if values["category_code"] else None
    next_type = values.get("field_type", field.field_type)
    next_options = values.get("options", field.options)
    next_validation = values.get("validation_config", field.validation_config)
    next_validation, next_options = validate_form_field_configuration(
        next_type, next_validation, next_options
    )
    values["validation_config"] = next_validation
    values["options"] = next_options

    next_category_code = values.get("category_code", field.category_code)
    next_field_key = values.get("field_key", field.field_key)
    ensure_form_field_scope_is_unique(
        db, version.id, next_field_key, next_category_code, exclude_field_id=field.id
    )
    if next_category_code and not db.query(PolicyVersionCategory.id).filter(
        PolicyVersionCategory.policy_version_id == version.id,
        PolicyVersionCategory.category_code == next_category_code,
    ).first():
        raise HTTPException(status_code=422, detail="Category does not belong to this policy version.")

    for key, value in values.items():
        setattr(field, key, value)
    db.add(AuditLog(
        actor_user_id=admin.id,
        action="POLICY_FORM_FIELD_UPDATED",
        details={"policy_version_id": version.id, "field_id": field.id, "changed_fields": sorted(values.keys())},
    ))
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise HTTPException(status_code=409, detail="The updated field conflicts with another field.")
    db.refresh(field)
    return serialize_form_field(field)


@router.get("/{policy_version_id}/categories")
def list_policy_version_categories(
    policy_version_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_policy_admin),
):
    version = db.query(PolicyVersion).filter(PolicyVersion.id == policy_version_id).first()
    if not version:
        raise HTTPException(status_code=404, detail="Policy version not found.")
    rows = db.query(PolicyVersionCategory).filter(
        PolicyVersionCategory.policy_version_id == version.id
    ).order_by(PolicyVersionCategory.category_code).all()
    return [{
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
    } for item in rows]
