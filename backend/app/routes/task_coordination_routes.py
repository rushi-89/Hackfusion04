"""Department task coordination APIs.

The parent grievance remains the citizen-facing case. These endpoints manage
its independent departmental work items without creating extra Resolution rows.
"""

from datetime import datetime, timedelta, timezone
import logging
import hmac
import os

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.models.audit_log import AuditLog
from app.models.department import Department
from app.models.grievance import Grievance
from app.models.role_profiles import DepartmentAdmin, Officer
from app.models.task_coordination import (
    GrievanceTask,
    TaskDependency,
    TaskEscalation,
    TaskTransferHistory,
)
from app.models.user import User
from app.models.workflow import Notification
from app.schemas.task_coordination import (
    GrievanceTaskCreate,
    TaskAssignmentRequest,
    TaskCompletionRequest,
    TaskDepartmentReviewRequest,
    TaskDependencyCreate,
    TaskEscalationDecisionRequest,
    TaskProgressRequest,
    TaskTransferRequest,
    GrievanceTransferRequest,
)
from app.services.task_coordination import (
    dependency_would_create_cycle,
    handoff_loop_detected,
)


router = APIRouter(prefix="/api/coordination", tags=["Department task coordination"])
logger = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime) -> datetime:
    """Normalize database datetimes (SQLite may return naive values) to UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _department_for_admin(db: Session, user: User) -> int:
    profile = db.query(DepartmentAdmin).filter(
        DepartmentAdmin.user_id == user.id
    ).first()
    if not profile:
        raise HTTPException(status_code=403, detail="Department admin profile is missing.")
    return profile.department_id


def _get_task(db: Session, task_id: int, *, lock: bool = False) -> GrievanceTask:
    query = db.query(GrievanceTask).filter(GrievanceTask.id == task_id)
    if lock:
        query = query.with_for_update()
    task = query.first()
    if not task:
        raise HTTPException(status_code=404, detail="Department task not found.")

    # A task keeps the exact policy provenance captured at creation. If the
    # parent grievance is later changed or corrupted, stop task operations
    # rather than silently applying a different policy context.
    parent_policy_version_id = db.query(Grievance.policy_version_id).filter(
        Grievance.id == task.grievance_id
    ).scalar()
    if parent_policy_version_id != task.policy_version_id:
        raise HTTPException(
            status_code=409,
            detail=(
                "Task policy provenance does not match its parent grievance. "
                "System Admin review is required before this task can be used."
            ),
        )
    return task


def _get_department(db: Session, department_id: int) -> Department:
    department = db.query(Department).filter(
        Department.id == department_id,
        Department.is_active.is_(True),
    ).first()
    if not department:
        raise HTTPException(status_code=404, detail="Active department not found.")
    return department


def _require_task_access(db: Session, user: User, task: GrievanceTask) -> None:
    if user.role == "system_admin":
        return
    if user.role == "department_admin":
        if task.department_id == _department_for_admin(db, user):
            return
        raise HTTPException(status_code=404, detail="Department task not found.")
    if user.role == "officer" and task.assigned_officer_id == user.id:
        return
    raise HTTPException(status_code=403, detail="You are not authorized to access this department task.")


def _valid_officer(db: Session, officer_id: int, department_id: int) -> User:
    row = (
        db.query(User, Officer)
        .join(Officer, Officer.user_id == User.id)
        .filter(
            User.id == officer_id,
            User.role == "officer",
            User.is_active.is_(True),
            Officer.department_id == department_id,
            Officer.activation_pending.is_(False),
            Officer.availability_status.in_(["available", "busy"]),
        )
        .first()
    )
    if not row:
        raise HTTPException(
            status_code=422,
            detail="Select an active officer belonging to the task's department.",
        )
    return row[0]


def _audit(
    db: Session,
    task: GrievanceTask,
    actor: User | None,
    action: str,
    details: dict,
) -> None:
    db.add(AuditLog(
        task_id=task.id,
        grievance_id=task.grievance_id,
        actor_user_id=actor.id if actor else None,
        action=action,
        details={
            **(details or {}),
            # Keep the policy snapshot attached to the task in every lifecycle audit event.
            "policy_version_id": task.policy_version_id,
        },
    ))


def _notify_user(
    db: Session,
    user_id: int,
    task: GrievanceTask,
    title: str,
    message: str,
    notification_type: str = "task",
) -> None:
    db.add(Notification(
        user_id=user_id,
        grievance_id=task.grievance_id,
        task_id=task.id,
        type=notification_type,
        title=title[:160],
        message=message[:1000],
    ))


def _notify_department_admins(
    db: Session,
    department_id: int,
    task: GrievanceTask,
    title: str,
    message: str,
) -> None:
    admin_ids = db.query(DepartmentAdmin.user_id).filter(
        DepartmentAdmin.department_id == department_id
    ).all()
    for (user_id,) in admin_ids:
        _notify_user(db, user_id, task, title, message)


def _notify_system_admins(
    db: Session,
    task: GrievanceTask,
    title: str,
    message: str,
) -> int | None:
    admin_ids = db.query(User.id).filter(
        User.role == "system_admin",
        User.is_active.is_(True),
    ).order_by(User.id).all()
    for (user_id,) in admin_ids:
        _notify_user(db, user_id, task, title, message, "escalation")
    return admin_ids[0][0] if admin_ids else None


def _dependencies_complete(db: Session, task_id: int) -> bool:
    statuses = (
        db.query(GrievanceTask.status)
        .join(TaskDependency, TaskDependency.depends_on_task_id == GrievanceTask.id)
        .filter(TaskDependency.task_id == task_id)
        .all()
    )
    return all(status == "completed" for (status,) in statuses)


def _refresh_ready_dependents(db: Session, completed_task: GrievanceTask) -> list[int]:
    """Release tasks whose complete prerequisite set is now satisfied."""
    dependency_rows = db.query(TaskDependency).filter(
        TaskDependency.depends_on_task_id == completed_task.id
    ).all()
    released_ids: list[int] = []
    for dependency in dependency_rows:
        dependent = db.query(GrievanceTask).filter(
            GrievanceTask.id == dependency.task_id
        ).with_for_update().first()
        if not dependent or dependent.status != "blocked":
            continue
        if not _dependencies_complete(db, dependent.id):
            continue
        dependent.status = "ready"
        released_ids.append(dependent.id)
        actor_id = completed_task.completed_by_user_id or completed_task.created_by_user_id
        actor = db.query(User).filter(User.id == actor_id).first() if actor_id else None
        _audit(
            db,
            dependent,
            actor,
            "task_dependency_released",
            {"completed_prerequisite_task_id": completed_task.id},
        )
        message = (
            f"Task #{dependent.id} is ready because prerequisite task "
            f"#{completed_task.id} has been completed."
        )
        if dependent.assigned_officer_id:
            _notify_user(
                db, dependent.assigned_officer_id, dependent,
                "Department task is ready", message,
            )
        _notify_department_admins(
            db, dependent.department_id, dependent,
            "Department task is ready", message,
        )
    return released_ids


def _task_payload(db: Session, task: GrievanceTask) -> dict:
    department = db.query(Department).filter(
        Department.id == task.department_id
    ).first()
    officer = db.query(User).filter(
        User.id == task.assigned_officer_id
    ).first() if task.assigned_officer_id else None
    dependency_rows = db.query(TaskDependency).filter(
        TaskDependency.task_id == task.id
    ).order_by(TaskDependency.id).all()
    dependencies = []
    for dependency in dependency_rows:
        prerequisite = db.query(GrievanceTask).filter(
            GrievanceTask.id == dependency.depends_on_task_id
        ).first()
        if prerequisite:
            dependencies.append({
                "task_id": prerequisite.id,
                "title": prerequisite.title,
                "department_id": prerequisite.department_id,
                "status": prerequisite.status,
            })
    is_overdue = (
        task.status not in {"completed", "cancelled"}
        and _as_utc(task.deadline) < _now()
    )
    overdue_seconds = max(0, int((_now() - _as_utc(task.deadline)).total_seconds())) if is_overdue else 0
    return {
        "id": task.id,
        "grievance_id": task.grievance_id,
        "policy_version_id": task.policy_version_id,
        "is_overdue": is_overdue,
        "overdue_seconds": overdue_seconds,
        "title": task.title,
        "description": task.description,
        "department_id": task.department_id,
        "department_name": department.name if department else None,
        "assigned_officer_id": task.assigned_officer_id,
        "assigned_officer_name": officer.full_name if officer else None,
        "created_by_user_id": task.created_by_user_id,
        "deadline": task.deadline,
        "status": task.status,
        "priority": task.priority,
        "required_for_closure": task.required_for_closure,
        "completion_note": task.completion_note,
        "completion_evidence": task.completion_evidence or [],
        "completion_submitted_at": task.completion_submitted_at,
        "completion_submitted_by_user_id": task.completion_submitted_by_user_id,
        "completed_at": task.completed_at,
        "completed_by_user_id": task.completed_by_user_id,
        "department_review_note": task.department_review_note,
        "department_reviewed_at": task.department_reviewed_at,
        "department_reviewed_by_user_id": task.department_reviewed_by_user_id,
        "progress_revision": task.progress_revision,
        "last_progress_at": task.last_progress_at,
        "is_transfer_locked": task.is_transfer_locked,
        "transfer_locked_at": task.transfer_locked_at,
        "transfer_locked_reason": task.transfer_locked_reason,
        "dependencies": dependencies,
        "created_at": task.created_at,
        "updated_at": task.updated_at,
    }


def _escalation_payload(db: Session, escalation: TaskEscalation) -> dict:
    task = db.query(GrievanceTask).filter(
        GrievanceTask.id == escalation.task_id
    ).first()
    assigned_to = db.query(User).filter(
        User.id == escalation.assigned_to_user_id
    ).first() if escalation.assigned_to_user_id else None
    final_department = db.query(Department).filter(
        Department.id == escalation.final_department_id
    ).first() if escalation.final_department_id else None
    return {
        "id": escalation.id,
        "task_id": escalation.task_id,
        "task": _task_payload(db, task) if task else None,
        "escalation_type": escalation.escalation_type,
        "reason": escalation.reason,
        "transfer_path": escalation.transfer_path or [],
        "status": escalation.status,
        "assigned_to_user_id": escalation.assigned_to_user_id,
        "assigned_to_name": assigned_to.full_name if assigned_to else None,
        "final_department_id": escalation.final_department_id,
        "final_department_name": final_department.name if final_department else None,
        "decision_by_user_id": escalation.decision_by_user_id,
        "decision_reason": escalation.decision_reason,
        "detected_at": escalation.detected_at,
        "resolved_at": escalation.resolved_at,
    }


@router.get("/workload/overview")
def get_department_workload_overview(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Return operational workload and deadline signals for system administrators."""
    if current_user.role != "system_admin":
        raise HTTPException(
            status_code=403,
            detail="Only system administrators can view the cross-department workload overview.",
        )

    now = _now()
    due_soon_cutoff = now + timedelta(hours=48)
    departments = db.query(Department).filter(
        Department.is_active.is_(True)
    ).order_by(Department.name.asc()).all()
    tasks = db.query(GrievanceTask).order_by(
        GrievanceTask.deadline.asc(),
        GrievanceTask.id.asc(),
    ).all()

    tasks_by_department: dict[int, list[GrievanceTask]] = {}
    for task in tasks:
        tasks_by_department.setdefault(task.department_id, []).append(task)

    department_rows = []
    totals = {
        "total_tasks": 0,
        "active_tasks": 0,
        "overdue_tasks": 0,
        "due_within_48_hours": 0,
        "blocked_tasks": 0,
        "unassigned_active_tasks": 0,
        "awaiting_department_approval": 0,
    }
    for department in departments:
        department_tasks = tasks_by_department.get(department.id, [])
        status_counts: dict[str, int] = {}
        overdue = []
        due_soon = []
        blocked = []
        unassigned = []
        awaiting_approval = 0

        for task in department_tasks:
            status_counts[task.status] = status_counts.get(task.status, 0) + 1
            active = task.status not in {"completed", "cancelled"}
            if active and _as_utc(task.deadline) < now:
                overdue.append(task)
            elif active and now <= _as_utc(task.deadline) <= due_soon_cutoff:
                due_soon.append(task)
            if task.status == "blocked":
                blocked.append(task)
            if active and task.assigned_officer_id is None:
                unassigned.append(task)
            if task.status == "awaiting_department":
                awaiting_approval += 1

        active_count = sum(
            1 for task in department_tasks
            if task.status not in {"completed", "cancelled"}
        )
        totals["total_tasks"] += len(department_tasks)
        totals["active_tasks"] += active_count
        totals["overdue_tasks"] += len(overdue)
        totals["due_within_48_hours"] += len(due_soon)
        totals["blocked_tasks"] += len(blocked)
        totals["unassigned_active_tasks"] += len(unassigned)
        totals["awaiting_department_approval"] += awaiting_approval

        attention_tasks = []
        seen_task_ids = set()
        for task, reason in (
            [(item, "overdue") for item in overdue]
            + [(item, "blocked") for item in blocked]
            + [(item, "due_within_48_hours") for item in due_soon]
            + [(item, "unassigned") for item in unassigned]
            + [
                (item, "awaiting_department_approval")
                for item in department_tasks
                if item.status == "awaiting_department"
            ]
        ):
            if task.id in seen_task_ids:
                continue
            seen_task_ids.add(task.id)
            attention_tasks.append({
                "task_id": task.id,
                "title": task.title,
                "status": task.status,
                "deadline": task.deadline,
                "attention_reason": reason,
            })
            if len(attention_tasks) >= 25:
                break

        department_rows.append({
            "department_id": department.id,
            "department_name": department.name,
            "total_tasks": len(department_tasks),
            "active_tasks": active_count,
            "status_counts": status_counts,
            "overdue_tasks": len(overdue),
            "due_within_48_hours": len(due_soon),
            "blocked_tasks": len(blocked),
            "unassigned_active_tasks": len(unassigned),
            "awaiting_department_approval": awaiting_approval,
            "attention_tasks": attention_tasks,
        })

    return {
        "generated_at": now,
        "due_soon_window_hours": 48,
        "totals": totals,
        "departments": department_rows,
    }


@router.get("/workload/department")
def get_own_department_workload(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Return task workload only for the authenticated Department Admin's department."""
    if current_user.role != "department_admin":
        raise HTTPException(
            status_code=403,
            detail="Only Department Admins can view their department workload.",
        )

    department_id = _department_for_admin(db, current_user)
    department = _get_department(db, department_id)
    now = _now()
    due_soon_cutoff = now + timedelta(hours=48)

    # Fail closed: exclude tasks whose recorded policy provenance no longer
    # matches their parent grievance.
    tasks = (
        db.query(GrievanceTask)
        .join(Grievance, Grievance.id == GrievanceTask.grievance_id)
        .filter(
            GrievanceTask.department_id == department_id,
            Grievance.policy_version_id == GrievanceTask.policy_version_id,
        )
        .order_by(GrievanceTask.deadline.asc(), GrievanceTask.id.asc())
        .all()
    )

    totals = {
        "total_tasks": len(tasks),
        "active_tasks": 0,
        "overdue_tasks": 0,
        "due_within_48_hours": 0,
        "blocked_tasks": 0,
        "unassigned_active_tasks": 0,
        "awaiting_department_approval": 0,
        "completed_tasks": 0,
    }
    attention_tasks = []
    officer_counts = {}
    for task in tasks:
        active = task.status not in {"completed", "cancelled"}
        if active:
            totals["active_tasks"] += 1
        else:
            if task.status == "completed":
                totals["completed_tasks"] += 1
        if active and task.deadline < now:
            totals["overdue_tasks"] += 1
            reason = "overdue"
        elif active and now <= task.deadline <= due_soon_cutoff:
            totals["due_within_48_hours"] += 1
            reason = "due_within_48_hours"
        elif task.status == "blocked":
            reason = "blocked"
        elif active and task.assigned_officer_id is None:
            reason = "unassigned"
        elif task.status == "awaiting_department":
            reason = "awaiting_department_approval"
        else:
            reason = None

        if task.status == "blocked":
            totals["blocked_tasks"] += 1
        if active and task.assigned_officer_id is None:
            totals["unassigned_active_tasks"] += 1
        if task.status == "awaiting_department":
            totals["awaiting_department_approval"] += 1

        if reason and len(attention_tasks) < 30:
            attention_tasks.append({
                "task_id": task.id,
                "grievance_id": task.grievance_id,
                "title": task.title,
                "status": task.status,
                "deadline": task.deadline,
                "assigned_officer_name": (
                    db.query(User.full_name).filter(User.id == task.assigned_officer_id).scalar()
                    if task.assigned_officer_id else None
                ),
                "attention_reason": reason,
            })

        officer_key = task.assigned_officer_id
        if officer_key not in officer_counts:
            officer = db.query(User).filter(User.id == officer_key).first() if officer_key else None
            officer_counts[officer_key] = {
                "officer_id": officer_key,
                "officer_name": officer.full_name if officer else "Unassigned",
                "total_tasks": 0,
                "active_tasks": 0,
                "overdue_tasks": 0,
                "completed_tasks": 0,
            }
        officer_row = officer_counts[officer_key]
        officer_row["total_tasks"] += 1
        if active:
            officer_row["active_tasks"] += 1
            if _as_utc(task.deadline) < now:
                officer_row["overdue_tasks"] += 1
        elif task.status == "completed":
            officer_row["completed_tasks"] += 1

    return {
        "generated_at": now,
        "department_id": department.id,
        "department_name": department.name,
        "due_soon_window_hours": 48,
        "totals": totals,
        "officer_workload": sorted(
            officer_counts.values(),
            key=lambda item: (-item["active_tasks"], item["officer_name"]),
        ),
        "attention_tasks": attention_tasks,
    }


@router.get("/workload/officer-recommendations")
def get_officer_workload_recommendations(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Rank eligible officers using current workload; never changes assignments."""
    if current_user.role != "department_admin":
        raise HTTPException(
            status_code=403,
            detail="Only Department Admins can view officer workload recommendations.",
        )

    department_id = _department_for_admin(db, current_user)
    department = _get_department(db, department_id)
    now = _now()
    due_soon_cutoff = now + timedelta(hours=48)

    officers = (
        db.query(User, Officer)
        .join(Officer, Officer.user_id == User.id)
        .filter(
            User.role == "officer",
            User.is_active.is_(True),
            Officer.department_id == department_id,
            Officer.activation_pending.is_(False),
        )
        .order_by(User.full_name.asc(), User.id.asc())
        .all()
    )

    # Only count tasks whose policy provenance still matches the parent case.
    tasks = (
        db.query(GrievanceTask)
        .join(Grievance, Grievance.id == GrievanceTask.grievance_id)
        .filter(
            GrievanceTask.department_id == department_id,
            Grievance.policy_version_id == GrievanceTask.policy_version_id,
        )
        .all()
    )

    stats = {}
    for user, profile in officers:
        stats[user.id] = {
            "officer_id": user.id,
            "officer_name": user.full_name,
            "designation": profile.designation,
            "availability_status": profile.availability_status,
            "eligible_for_assignment": profile.availability_status in {"available", "busy"},
            "active_tasks": 0,
            "overdue_tasks": 0,
            "due_within_48_hours": 0,
            "in_progress_tasks": 0,
            "awaiting_department_tasks": 0,
        }

    unassigned_tasks = []
    for task in tasks:
        active = task.status not in {"completed", "cancelled"}
        if active and task.assigned_officer_id is None:
            unassigned_tasks.append(task)
        row = stats.get(task.assigned_officer_id)
        if not row or not active:
            continue
        row["active_tasks"] += 1
        if task.deadline < now:
            row["overdue_tasks"] += 1
        elif now <= _as_utc(task.deadline) <= due_soon_cutoff:
            row["due_within_48_hours"] += 1
        if task.status == "in_progress":
            row["in_progress_tasks"] += 1
        if task.status == "awaiting_department":
            row["awaiting_department_tasks"] += 1

    ranked = []
    for row in stats.values():
        # Lower active workload is the primary signal; overdue work breaks ties.
        row["recommendation_score"] = (
            row["active_tasks"] * 10 + row["overdue_tasks"] * 5
            + row["due_within_48_hours"] * 2
        )
        row["recommendation_rank"] = None
        if row["eligible_for_assignment"]:
            ranked.append(row)

    ranked.sort(key=lambda item: (
        item["recommendation_score"],
        item["active_tasks"],
        item["overdue_tasks"],
        item["officer_name"].lower(),
        item["officer_id"],
    ))
    for rank, row in enumerate(ranked, start=1):
        row["recommendation_rank"] = rank

    return {
        "generated_at": now,
        "department_id": department.id,
        "department_name": department.name,
        "ranking_method": "Lowest workload score first: active tasks × 10 + overdue tasks × 5 + tasks due within 48 hours × 2.",
        "eligible_officers": ranked,
        "other_officers": [
            row for row in stats.values() if not row["eligible_for_assignment"]
        ],
        "unassigned_active_tasks": [
            {
                "task_id": task.id,
                "title": task.title,
                "status": task.status,
                "deadline": task.deadline,
                "priority": task.priority,
            }
            for task in sorted(unassigned_tasks, key=lambda item: (item.deadline, item.id))[:20]
        ],
        "unassigned_active_count": len(unassigned_tasks),
        "assignments_changed": False,
    }


@router.get("/recommendations")
def list_multi_department_recommendations(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Return evidence-backed multi-department recommendations to system admins."""
    if current_user.role != "system_admin":
        raise HTTPException(
            status_code=403,
            detail="Only system administrators can review cross-department recommendations.",
        )

    departments = db.query(Department).filter(
        Department.is_active.is_(True)
    ).all()
    department_by_code = {
        str(item.department_code).strip().upper(): item
        for item in departments
    }

    grievances = db.query(Grievance).filter(
        Grievance.ai_review_data.isnot(None)
    ).order_by(Grievance.created_at.desc()).limit(250).all()

    blocked_statuses = {
        "pending_review", "awaiting_department", "awaiting_citizen",
        "resolved", "rejected", "closed", "cancelled",
    }
    recommendations = []
    for grievance in grievances:
        review_data = grievance.ai_review_data if isinstance(grievance.ai_review_data, dict) else {}
        impacts = review_data.get("multi_department_impacts")
        if not isinstance(impacts, list):
            continue

        normalized_impacts = []
        seen_codes = set()
        for impact in impacts:
            if not isinstance(impact, dict):
                continue
            code = str(impact.get("department_code") or "").strip().upper()
            department = department_by_code.get(code)
            if not department or code in seen_codes:
                continue
            seen_codes.add(code)
            normalized_impacts.append({
                "department_code": code,
                "department_id": department.id,
                "department_name": department.name,
                "service": impact.get("service") or "",
                "evidence": impact.get("evidence"),
                "work_summary": impact.get("work_summary") or "",
                "confidence": impact.get("confidence"),
                "source": impact.get("source") or "ai_evidence_review",
            })

        if len(normalized_impacts) < 2:
            continue

        existing_tasks = db.query(GrievanceTask).filter(
            GrievanceTask.grievance_id == grievance.id
        ).order_by(GrievanceTask.created_at, GrievanceTask.id).all()
        existing_departments = {task.department_id for task in existing_tasks}
        can_create_tasks = (
            not grievance.requires_human_review
            and grievance.department_id is not None
            and grievance.status not in blocked_statuses
        )
        if grievance.requires_human_review:
            eligibility_reason = "Complete the initial human review and routing before creating departmental tasks."
        elif not grievance.department_id:
            eligibility_reason = "Route the grievance to its primary department before creating departmental tasks."
        elif grievance.status in blocked_statuses:
            eligibility_reason = "Departmental tasks cannot be created at the current grievance stage."
        else:
            eligibility_reason = ""

        suggested_dependencies = review_data.get("multi_department_suggested_dependencies")
        if not isinstance(suggested_dependencies, list):
            suggested_dependencies = []
        dependencies = []
        for dependency in suggested_dependencies:
            if not isinstance(dependency, dict):
                continue
            waiting_code = str(dependency.get("task_department_code") or "").strip().upper()
            prerequisite_code = str(dependency.get("depends_on_department_code") or "").strip().upper()
            if waiting_code not in seen_codes or prerequisite_code not in seen_codes:
                continue
            dependencies.append({
                "task_department_code": waiting_code,
                "depends_on_department_code": prerequisite_code,
                "reason": dependency.get("reason") or "",
                "confidence": dependency.get("confidence"),
                "requires_human_confirmation": True,
            })

        recommendations.append({
            "grievance_id": grievance.id,
            "title": grievance.title,
            "location": grievance.location,
            "status": grievance.status,
            "priority": grievance.priority,
            "category_code": grievance.category_code,
            "sla_due_at": grievance.sla_due_at,
            "requires_human_review": grievance.requires_human_review,
            "detection_status": review_data.get("multi_department_detection_status"),
            "can_create_tasks": can_create_tasks,
            "eligibility_reason": eligibility_reason,
            "impacts": normalized_impacts,
            "suggested_dependencies": dependencies,
            "existing_tasks": [
                {
                    "id": task.id,
                    "title": task.title,
                    "department_id": task.department_id,
                    "status": task.status,
                }
                for task in existing_tasks
            ],
            "existing_department_ids": sorted(existing_departments),
        })

    return recommendations


@router.get("/tasks")
def list_department_tasks(
    status: str | None = Query(default=None),
    grievance_id: int | None = Query(default=None, gt=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List tasks visible to the caller, using the same server-side role scope."""
    if current_user.role not in {"system_admin", "department_admin", "officer"}:
        raise HTTPException(status_code=403, detail="Staff access is required to view departmental tasks.")
    valid_statuses = {
        "blocked", "ready", "in_progress", "awaiting_department",
        "rework_required", "completed", "cancelled",
    }
    if status is not None and status not in valid_statuses:
        raise HTTPException(status_code=422, detail="Invalid department task status.")

    query = db.query(GrievanceTask)
    if current_user.role == "department_admin":
        query = query.filter(
            GrievanceTask.department_id == _department_for_admin(db, current_user)
        )
    elif current_user.role == "officer":
        query = query.filter(
            GrievanceTask.assigned_officer_id == current_user.id
        )
    if grievance_id is not None:
        query = query.filter(GrievanceTask.grievance_id == grievance_id)
    if status is not None:
        query = query.filter(GrievanceTask.status == status)

    rows = query.order_by(
        GrievanceTask.deadline.asc(),
        GrievanceTask.id.asc(),
    ).limit(200).all()
    return [_task_payload(db, task) for task in rows]


@router.get("/grievances/{grievance_id}/tasks")
def list_grievance_tasks(
    grievance_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    grievance = db.query(Grievance).filter(
        Grievance.id == grievance_id
    ).first()
    if not grievance:
        raise HTTPException(status_code=404, detail="Grievance not found.")

    query = db.query(GrievanceTask).filter(
        GrievanceTask.grievance_id == grievance_id
    )
    if current_user.role == "system_admin":
        pass
    elif current_user.role == "department_admin":
        query = query.filter(
            GrievanceTask.department_id == _department_for_admin(db, current_user)
        )
    elif current_user.role == "officer":
        query = query.filter(
            GrievanceTask.assigned_officer_id == current_user.id
        )
    else:
        raise HTTPException(status_code=403, detail="Staff access is required to view departmental tasks.")

    tasks = query.order_by(GrievanceTask.created_at, GrievanceTask.id).all()
    return [_task_payload(db, task) for task in tasks]


@router.post("/grievances/{grievance_id}/tasks", status_code=201)
def create_grievance_task(
    grievance_id: int,
    data: GrievanceTaskCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role not in {"system_admin", "department_admin"}:
        raise HTTPException(status_code=403, detail="Only a system admin or department admin can create departmental tasks.")

    grievance = db.query(Grievance).filter(
        Grievance.id == grievance_id
    ).with_for_update().first()
    if not grievance:
        raise HTTPException(status_code=404, detail="Grievance not found.")
    if grievance.requires_human_review or not grievance.department_id:
        raise HTTPException(status_code=409, detail="This grievance must complete its initial review and department routing before departmental tasks can be created.")

    # Sensitive or identity-protected grievances may enter departmental
    # coordination only after an explicit System Admin review is recorded.
    # Do not block them merely because the privacy flags remain enabled:
    # those flags must continue protecting the citizen after approval.
    if (
        (grievance.is_sensitive or grievance.identity_hiding)
        and (grievance.reviewed_by_user_id is None or grievance.reviewed_at is None)
    ):
        raise HTTPException(
            status_code=409,
            detail="Sensitive or identity-protected grievances require a recorded System Admin review before departmental tasks can be created.",
        )
    if grievance.status in {
        "pending_review", "awaiting_department", "awaiting_citizen",
        "resolved", "rejected", "closed", "cancelled",
    }:
        raise HTTPException(status_code=409, detail="Departmental tasks cannot be added at this grievance stage.")
    if _as_utc(data.deadline) <= _now():
        raise HTTPException(status_code=422, detail="Task deadline must be in the future.")

    department = _get_department(db, data.department_id)
    if current_user.role == "department_admin":
        owning_department_id = _department_for_admin(db, current_user)
        if department.id != owning_department_id:
            raise HTTPException(status_code=403, detail="Department admins can create tasks only for their own department.")
        already_owns_task = db.query(GrievanceTask.id).filter(
            GrievanceTask.grievance_id == grievance_id,
            GrievanceTask.department_id == owning_department_id,
        ).first() is not None
        if grievance.department_id != owning_department_id and not already_owns_task:
            raise HTTPException(
                status_code=403,
                detail="Your department must be the grievance's current owner or already own a linked task before adding another task.",
            )

    if len(set(data.dependency_task_ids)) != len(data.dependency_task_ids):
        raise HTTPException(status_code=422, detail="A prerequisite task may be included only once.")

    prerequisites = []
    if data.dependency_task_ids:
        prerequisites = db.query(GrievanceTask).filter(
            GrievanceTask.id.in_(data.dependency_task_ids),
            GrievanceTask.grievance_id == grievance_id,
        ).all()
        if len(prerequisites) != len(data.dependency_task_ids):
            raise HTTPException(status_code=422, detail="Every prerequisite must belong to this grievance.")
        if any(item.policy_version_id != grievance.policy_version_id for item in prerequisites):
            raise HTTPException(
                status_code=409,
                detail="A prerequisite task has policy provenance inconsistent with its parent grievance. System Admin review is required.",
            )
        if any(item.status == "cancelled" for item in prerequisites):
            raise HTTPException(
                status_code=409,
                detail="Cancelled tasks cannot be used as prerequisites. Select an active or completed task.",
            )
    if current_user.role == "department_admin" and any(
        item.department_id != department.id for item in prerequisites
    ):
        raise HTTPException(
            status_code=403,
            detail="Only a system admin can create cross-department task dependencies.",
        )
    if data.assigned_officer_id:
        _valid_officer(db, data.assigned_officer_id, department.id)

    blocked = any(item.status != "completed" for item in prerequisites)
    task = GrievanceTask(
        grievance_id=grievance_id,
        policy_version_id=grievance.policy_version_id,
        title=data.title.strip(),
        description=data.description.strip() if data.description else None,
        department_id=department.id,
        assigned_officer_id=data.assigned_officer_id,
        created_by_user_id=current_user.id,
        deadline=data.deadline,
        status="blocked" if blocked else "ready",
        priority=data.priority,
        required_for_closure=data.required_for_closure,
    )
    db.add(task)
    db.flush()

    for prerequisite in prerequisites:
        db.add(TaskDependency(
            task_id=task.id,
            depends_on_task_id=prerequisite.id,
            created_by_user_id=current_user.id,
        ))

    _audit(db, task, current_user, "task_created", {
        "department_id": department.id,
        "policy_version_id": task.policy_version_id,
        "deadline": data.deadline.isoformat(),
        "dependency_task_ids": data.dependency_task_ids,
        "required_for_closure": data.required_for_closure,
    })
    if data.assigned_officer_id:
        _notify_user(
            db, data.assigned_officer_id, task,
            "New departmental task assigned",
            f"You have been assigned task #{task.id}: {task.title}.",
        )
    else:
        _notify_department_admins(
            db, department.id, task,
            "New departmental task created",
            f"Task #{task.id} is ready for assignment in your department.",
        )

    db.commit()
    db.refresh(task)
    return _task_payload(db, task)


@router.get("/tasks/{task_id}")
def get_department_task(
    task_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    task = _get_task(db, task_id)
    _require_task_access(db, current_user, task)
    return _task_payload(db, task)


@router.post("/tasks/{task_id}/dependencies", status_code=201)
def add_task_dependency(
    task_id: int,
    data: TaskDependencyCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    task = _get_task(db, task_id, lock=True)
    prerequisite = _get_task(db, data.depends_on_task_id)
    if current_user.role == "department_admin":
        department_id = _department_for_admin(db, current_user)
        if task.department_id != department_id or prerequisite.department_id != department_id:
            raise HTTPException(status_code=403, detail="Department admins can link dependencies only between tasks owned by their department.")
    elif current_user.role != "system_admin":
        raise HTTPException(status_code=403, detail="Only a system admin or authorized department admin can change dependencies.")

    # Serialize graph edits for this grievance so two concurrent requests
    # cannot independently pass cycle validation and create a combined cycle.
    db.query(Grievance.id).filter(
        Grievance.id == task.grievance_id
    ).with_for_update().first()
    if task.grievance_id != prerequisite.grievance_id:
        raise HTTPException(status_code=422, detail="Dependencies must belong to the same parent grievance.")
    if task.status not in {"ready", "blocked"} or task.progress_revision > 0:
        raise HTTPException(status_code=409, detail="Dependencies cannot be changed after work has started.")
    if prerequisite.status == "cancelled":
        raise HTTPException(
            status_code=409,
            detail="A cancelled task cannot be used as a prerequisite. Select an active or completed task.",
        )
    if task.is_transfer_locked:
        raise HTTPException(status_code=423, detail="This task is transfer-locked pending senior review.")
    existing = db.query(TaskDependency).filter(
        TaskDependency.task_id == task.id,
        TaskDependency.depends_on_task_id == prerequisite.id,
    ).first()
    if existing:
        raise HTTPException(status_code=409, detail="This dependency already exists.")

    edges = db.query(
        TaskDependency.task_id,
        TaskDependency.depends_on_task_id,
    ).all()
    if dependency_would_create_cycle(edges, task.id, prerequisite.id):
        raise HTTPException(status_code=422, detail="This dependency would create a cycle. Task dependencies must form an acyclic graph.")

    db.add(TaskDependency(
        task_id=task.id,
        depends_on_task_id=prerequisite.id,
        created_by_user_id=current_user.id,
    ))
    db.flush()
    task.status = "ready" if _dependencies_complete(db, task.id) else "blocked"
    _audit(db, task, current_user, "task_dependency_added", {
        "depends_on_task_id": prerequisite.id,
    })
    db.commit()
    db.refresh(task)
    return _task_payload(db, task)


@router.post("/tasks/{task_id}/assign")
def assign_department_task(
    task_id: int,
    data: TaskAssignmentRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    task = _get_task(db, task_id, lock=True)
    if current_user.role == "department_admin":
        if task.department_id != _department_for_admin(db, current_user):
            raise HTTPException(status_code=404, detail="Department task not found.")
    elif current_user.role != "system_admin":
        raise HTTPException(status_code=403, detail="Only a system admin or the task's department admin can assign an officer.")

    if task.is_transfer_locked:
        raise HTTPException(status_code=423, detail="This task is transfer-locked pending senior review.")
    if task.status not in {"ready", "in_progress", "rework_required"}:
        raise HTTPException(status_code=409, detail="Only ready, in-progress or rework tasks can be assigned.")
    officer = _valid_officer(db, data.officer_id, task.department_id)
    previous_officer_id = task.assigned_officer_id
    task.assigned_officer_id = officer.id
    _audit(db, task, current_user, "task_assigned", {
        "previous_officer_id": previous_officer_id,
        "assigned_officer_id": officer.id,
    })
    _notify_user(
        db, officer.id, task,
        "Departmental task assigned",
        f"You are now responsible for task #{task.id}: {task.title}.",
    )
    db.commit()
    db.refresh(task)
    return _task_payload(db, task)


@router.post("/tasks/{task_id}/progress")
def update_task_progress(
    task_id: int,
    data: TaskProgressRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    task = _get_task(db, task_id, lock=True)
    _require_task_access(db, current_user, task)
    if current_user.role != "officer" or task.assigned_officer_id != current_user.id:
        raise HTTPException(status_code=403, detail="Only the officer assigned to this task can record work progress.")
    if task.is_transfer_locked:
        raise HTTPException(status_code=423, detail="This task is transfer-locked pending senior review.")
    if task.status not in {"ready", "in_progress", "rework_required"}:
        raise HTTPException(status_code=409, detail="This task is not ready for work.")
    if not _dependencies_complete(db, task.id):
        task.status = "blocked"
        db.commit()
        raise HTTPException(status_code=409, detail="This task is blocked until all prerequisite tasks are completed.")

    task.status = "in_progress"
    task.progress_revision += 1
    task.last_progress_at = _now()
    _audit(db, task, current_user, "task_progress_recorded", {
        "progress_revision": task.progress_revision,
        "note": data.note.strip(),
        "evidence": data.evidence,
    })
    db.commit()
    db.refresh(task)
    return _task_payload(db, task)


@router.post("/tasks/{task_id}/complete")
def complete_department_task(
    task_id: int,
    data: TaskCompletionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    task = _get_task(db, task_id, lock=True)
    _require_task_access(db, current_user, task)
    if current_user.role != "officer" or task.assigned_officer_id != current_user.id:
        raise HTTPException(status_code=403, detail="Only the officer assigned to this task can complete it.")
    if task.is_transfer_locked:
        raise HTTPException(status_code=423, detail="This task is transfer-locked pending senior review.")
    if task.status != "in_progress":
        raise HTTPException(status_code=409, detail="Record work progress before submitting this task for review.")
    if not _dependencies_complete(db, task.id):
        raise HTTPException(status_code=409, detail="This task cannot be submitted while prerequisites remain unfinished.")

    now = _now()
    task.status = "awaiting_department"
    task.completion_note = data.completion_note.strip()
    task.completion_evidence = data.evidence
    task.completion_submitted_at = now
    task.completion_submitted_by_user_id = current_user.id
    task.completed_at = None
    task.completed_by_user_id = None
    task.department_review_note = None
    task.department_reviewed_at = None
    task.department_reviewed_by_user_id = None
    task.progress_revision += 1
    task.last_progress_at = now
    _audit(db, task, current_user, "task_completion_submitted", {
        "completion_note": task.completion_note,
        "completion_evidence": data.evidence,
        "progress_revision": task.progress_revision,
    })
    _notify_department_admins(
        db, task.department_id, task,
        "Departmental task needs approval",
        f"Officer {current_user.full_name} submitted task #{task.id} for department approval. Review the completion summary and evidence.",
    )
    db.commit()
    db.refresh(task)
    result = _task_payload(db, task)
    result["released_dependent_task_ids"] = []
    return result


@router.post("/tasks/{task_id}/approve")
def approve_department_task(
    task_id: int,
    data: TaskDepartmentReviewRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role != "department_admin":
        raise HTTPException(status_code=403, detail="Only the task's department admin can approve departmental completion.")
    task = _get_task(db, task_id, lock=True)
    if task.department_id != _department_for_admin(db, current_user):
        raise HTTPException(status_code=404, detail="Department task not found.")
    if task.status != "awaiting_department":
        raise HTTPException(status_code=409, detail="This task is not waiting for department approval.")

    now = _now()
    task.status = "completed"
    task.department_review_note = data.review_note
    task.department_reviewed_at = now
    task.department_reviewed_by_user_id = current_user.id
    task.completed_at = now
    task.completed_by_user_id = task.completion_submitted_by_user_id
    _audit(db, task, current_user, "task_department_approved", {
        "review_note": data.review_note,
        "completion_submitted_by_user_id": task.completion_submitted_by_user_id,
        "completion_submitted_at": task.completion_submitted_at.isoformat() if task.completion_submitted_at else None,
    })
    if task.assigned_officer_id:
        _notify_user(
            db, task.assigned_officer_id, task,
            "Department approved your task",
            f"Department administration approved task #{task.id}. Its required work is now accepted.",
        )

    # Release dependent tasks only after department approval. The explicit
    # flush is required because this session factory uses autoflush=False.
    db.flush()
    released_task_ids = _refresh_ready_dependents(db, task)
    db.commit()
    db.refresh(task)
    result = _task_payload(db, task)
    result["released_dependent_task_ids"] = released_task_ids
    return result


@router.post("/tasks/{task_id}/request-rework")
def request_department_task_rework(
    task_id: int,
    data: TaskDepartmentReviewRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role != "department_admin":
        raise HTTPException(status_code=403, detail="Only the task's department admin can request rework.")
    task = _get_task(db, task_id, lock=True)
    if task.department_id != _department_for_admin(db, current_user):
        raise HTTPException(status_code=404, detail="Department task not found.")
    if task.status != "awaiting_department":
        raise HTTPException(status_code=409, detail="This task is not waiting for department approval.")
    review_note = (data.review_note or "").strip()
    if len(review_note) < 10:
        raise HTTPException(status_code=422, detail="Provide a specific rework reason of at least 10 characters.")

    now = _now()
    task.status = "rework_required"
    task.department_review_note = review_note
    task.department_reviewed_at = now
    task.department_reviewed_by_user_id = current_user.id
    task.completed_at = None
    task.completed_by_user_id = None
    _audit(db, task, current_user, "task_rework_requested", {
        "review_note": review_note,
        "completion_submitted_by_user_id": task.completion_submitted_by_user_id,
        "completion_submitted_at": task.completion_submitted_at.isoformat() if task.completion_submitted_at else None,
    })
    if task.assigned_officer_id:
        _notify_user(
            db, task.assigned_officer_id, task,
            "Department requested task rework",
            f"Department administration requested changes to task #{task.id}: {review_note}",
        )
    db.commit()
    db.refresh(task)
    return _task_payload(db, task)


@router.post("/grievances/{grievance_id}/transfer")
def transfer_entire_grievance(
    grievance_id: int,
    data: GrievanceTransferRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Transfer the parent grievance without changing ownership of its linked tasks."""
    if current_user.role not in {"system_admin", "department_admin"}:
        raise HTTPException(
            status_code=403,
            detail="Only a system admin or the current department admin can transfer a grievance.",
        )

    grievance = db.query(Grievance).filter(
        Grievance.id == grievance_id
    ).with_for_update().first()
    if not grievance:
        raise HTTPException(status_code=404, detail="Grievance not found.")

    if current_user.role == "department_admin":
        source_department_id = _department_for_admin(db, current_user)
        if grievance.department_id != source_department_id:
            raise HTTPException(
                status_code=404,
                detail="Grievance not found in your department.",
            )
        if grievance.is_sensitive or grievance.identity_hiding:
            raise HTTPException(
                status_code=403,
                detail="Only a System Admin can transfer sensitive or identity-protected grievances.",
            )
    else:
        source_department_id = grievance.department_id

    if grievance.requires_human_review or grievance.status == "pending_review":
        raise HTTPException(
            status_code=409,
            detail="Complete the initial human review and routing before transferring this grievance.",
        )
    if grievance.status in {"resolved", "rejected", "closed", "cancelled"}:
        raise HTTPException(
            status_code=409,
            detail="Resolved, rejected, closed or cancelled grievances cannot be transferred.",
        )
    if source_department_id is None:
        raise HTTPException(
            status_code=409,
            detail="This grievance has no current department owner. Complete its initial routing first.",
        )

    destination = _get_department(db, data.to_department_id)
    if destination.id == source_department_id:
        raise HTTPException(
            status_code=422,
            detail="The destination must be different from the grievance's current department.",
        )

    # Whole-grievance transfer changes only the parent grievance owner.
    # Linked departmental tasks retain their own independent department owners.
    grievance.department_id = destination.id
    grievance.assigned_officer_id = None
    db.add(AuditLog(
        task_id=None,
        grievance_id=grievance.id,
        actor_user_id=current_user.id,
        action="grievance_transferred",
        details={
            "from_department_id": source_department_id,
            "to_department_id": destination.id,
            "reason": data.reason.strip(),
            "linked_task_ownership_changed": False,
        },
    ))

    _admin_ids = db.query(DepartmentAdmin.user_id).filter(
        DepartmentAdmin.department_id == destination.id
    ).all()
    for (admin_user_id,) in _admin_ids:
        db.add(Notification(
            user_id=admin_user_id,
            grievance_id=grievance.id,
            type="assignment",
            title="Grievance transferred to your department",
            message=(
                f"Grievance #{grievance.id} — {grievance.title} — has been transferred "
                f"to your department. Review the grievance and assign an officer."
            )[:1000],
        ))

    db.commit()
    db.refresh(grievance)
    return {
        "success": True,
        "grievance_id": grievance.id,
        "from_department_id": source_department_id,
        "to_department_id": destination.id,
        "to_department_name": destination.name,
        "assigned_officer_id": None,
        "linked_task_ownership_changed": False,
        "message": (
            f"Grievance #{grievance.id} transferred to {destination.name}. "
            "Existing linked departmental tasks retain their current owners."
        ),
    }


@router.post("/tasks/{task_id}/transfer")
def transfer_department_task(
    task_id: int,
    data: TaskTransferRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    task = _get_task(db, task_id, lock=True)
    if current_user.role == "department_admin":
        if task.department_id != _department_for_admin(db, current_user):
            raise HTTPException(status_code=404, detail="Department task not found.")
    elif current_user.role != "system_admin":
        raise HTTPException(status_code=403, detail="Only a system admin or the current department admin can transfer this task.")

    grievance = db.query(Grievance).filter(
        Grievance.id == task.grievance_id
    ).first()
    if not grievance:
        raise HTTPException(status_code=404, detail="Parent grievance not found.")

    # Cross-department transfers of protected cases require central oversight.
    # The System Admin remains able to coordinate the transfer when necessary.
    if (
        current_user.role == "department_admin"
        and (grievance.is_sensitive or grievance.identity_hiding)
    ):
        raise HTTPException(
            status_code=403,
            detail="Only a System Admin can transfer tasks belonging to sensitive or identity-protected grievances.",
        )

    if task.status in {"completed", "cancelled"}:
        raise HTTPException(status_code=409, detail="Completed or cancelled tasks cannot be transferred.")
    if task.status == "awaiting_department":
        raise HTTPException(status_code=409, detail="This task is awaiting department approval. Approve it or request rework before transferring ownership.")
    if task.is_transfer_locked:
        raise HTTPException(status_code=423, detail="Further transfers are locked pending senior review.")
    destination = _get_department(db, data.to_department_id)
    source_department_id = task.department_id
    if destination.id == source_department_id:
        raise HTTPException(status_code=422, detail="The destination must be a different department.")

    history = db.query(TaskTransferHistory).filter(
        TaskTransferHistory.task_id == task.id
    ).order_by(TaskTransferHistory.id).all()
    snapshots = [
        (item.from_department_id, item.to_department_id, item.progress_revision_at_transfer)
        for item in history
    ]
    loop_detected = handoff_loop_detected(
        snapshots,
        destination.id,
        task.progress_revision,
    )

    transfer = TaskTransferHistory(
        task_id=task.id,
        from_department_id=source_department_id,
        to_department_id=destination.id,
        transferred_by_user_id=current_user.id,
        transfer_reason=data.reason.strip(),
        progress_revision_at_transfer=task.progress_revision,
    )
    db.add(transfer)
    db.flush()
    task.department_id = destination.id
    task.assigned_officer_id = None
    dependencies_complete = _dependencies_complete(db, task.id)
    # A transfer changes ownership, not the department's prior rework decision.
    task.status = (
        "blocked" if not dependencies_complete
        else "rework_required" if task.status == "rework_required"
        else "ready"
    )

    transfer_path = [
        {
            "from_department_id": item.from_department_id,
            "to_department_id": item.to_department_id,
            "progress_revision_at_transfer": item.progress_revision_at_transfer,
            "transfer_id": item.id,
        }
        for item in history
    ]
    transfer_path.append({
        "from_department_id": source_department_id,
        "to_department_id": destination.id,
        "progress_revision_at_transfer": task.progress_revision,
        "transfer_id": transfer.id,
    })

    escalation = None
    if loop_detected:
        reason = (
            "The task has returned to a department that previously handed it off "
            "without a recorded increase in meaningful work progress. Further "
            "transfers are locked until a senior administrator reviews ownership."
        )
        senior_admin_id = _notify_system_admins(
            db, task,
            "Department task hand-off loop requires review",
            f"Task #{task.id} has returned to a previous department without recorded work progress. Review ownership; no department has been presumed at fault.",
        )
        task.is_transfer_locked = True
        task.transfer_locked_at = _now()
        task.transfer_locked_reason = reason
        escalation = TaskEscalation(
            task_id=task.id,
            escalation_type="handoff_loop",
            reason=reason,
            transfer_path=transfer_path,
            status="open",
            assigned_to_user_id=senior_admin_id,
        )
        db.add(escalation)
        _notify_department_admins(
            db, source_department_id, task,
            "Task ownership review opened",
            f"Task #{task.id} is transfer-locked for senior ownership review. Operational ownership remains with the current department until a decision.",
        )
        _notify_department_admins(
            db, destination.id, task,
            "Task ownership review opened",
            f"Task #{task.id} is transfer-locked for senior ownership review. Operational ownership remains with the current department until a decision.",
        )

    _audit(db, task, current_user, "task_transferred", {
        "from_department_id": source_department_id,
        "to_department_id": destination.id,
        "reason": data.reason.strip(),
        "handoff_loop_detected": loop_detected,
        "transfer_locked": loop_detected,
    })
    if not loop_detected:
        _notify_department_admins(
            db, destination.id, task,
            "Departmental task received",
            f"Task #{task.id} has been transferred to your department: {task.title}.",
        )

    db.commit()
    db.refresh(task)
    result = _task_payload(db, task)
    result["handoff_loop_detected"] = loop_detected
    result["escalation_id"] = escalation.id if escalation else None
    return result


@router.get("/tasks/{task_id}/history")
def get_department_task_history(
    task_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    task = _get_task(db, task_id)
    _require_task_access(db, current_user, task)
    transfers = db.query(TaskTransferHistory).filter(
        TaskTransferHistory.task_id == task.id
    ).order_by(TaskTransferHistory.id).all()
    transfer_history = []
    for item in transfers:
        source = db.query(Department).filter(Department.id == item.from_department_id).first()
        destination = db.query(Department).filter(Department.id == item.to_department_id).first()
        transfer_history.append({
            "id": item.id,
            "from_department_id": item.from_department_id,
            "from_department_name": source.name if source else None,
            "to_department_id": item.to_department_id,
            "to_department_name": destination.name if destination else None,
            "transferred_by_user_id": item.transferred_by_user_id,
            "reason": item.transfer_reason,
            "progress_revision_at_transfer": item.progress_revision_at_transfer,
            "created_at": item.created_at,
        })
    audit_rows = db.query(AuditLog).filter(
        AuditLog.task_id == task.id
    ).order_by(AuditLog.created_at, AuditLog.id).all()
    work_history = [{
        "id": row.id,
        "actor_user_id": row.actor_user_id,
        "action": row.action,
        "details": row.details or {},
        "created_at": row.created_at,
    } for row in audit_rows]
    return {
        "task_id": task.id,
        "transfers": transfer_history,
        "events": work_history,
    }


def _scan_overdue_department_tasks(db: Session, actor: User | None):
    now = _now()
    overdue_ids = [
        task_id
        for (task_id,) in db.query(GrievanceTask.id).filter(
            GrievanceTask.deadline < now,
            GrievanceTask.status.notin_(["completed", "cancelled"]),
        ).order_by(GrievanceTask.deadline.asc(), GrievanceTask.id.asc()).all()
    ]

    created_ids = []
    existing_ids = []
    for task_id in overdue_ids:
        # Lock the task so concurrent scans serialize before checking for an
        # existing deadline-breach record.
        task = db.query(GrievanceTask).filter(
            GrievanceTask.id == task_id
        ).with_for_update().first()
        if not task or task.status in {"completed", "cancelled"} or task.deadline >= now:
            continue

        existing = db.query(TaskEscalation.id).filter(
            TaskEscalation.task_id == task.id,
            TaskEscalation.escalation_type == "deadline_breach",
        ).first()
        if existing:
            existing_ids.append(existing[0])
            continue

        overdue_seconds = max(0, int((now - task.deadline).total_seconds()))
        reason = (
            f"Departmental task #{task.id} passed its deadline and remains "
            f"in status '{task.status}'. It is overdue by {overdue_seconds} seconds. "
            "System Admin review is required."
        )
        assigned_admin_id = _notify_system_admins(
            db,
            task,
            "Departmental task deadline breached",
            reason,
        )
        escalation = TaskEscalation(
            task_id=task.id,
            escalation_type="deadline_breach",
            reason=reason,
            transfer_path=[],
            status="open",
            assigned_to_user_id=assigned_admin_id,
        )
        db.add(escalation)
        db.flush()
        created_ids.append(escalation.id)
        _audit(db, task, actor, "task_deadline_escalated", {
            "escalation_id": escalation.id,
            "deadline": task.deadline.isoformat(),
            "overdue_seconds": overdue_seconds,
        })

    db.commit()
    return {
        "scanned_at": now,
        "overdue_tasks_found": len(overdue_ids),
        "escalations_created": len(created_ids),
        "existing_escalations_reused": len(existing_ids),
        "created_escalation_ids": created_ids,
    }



@router.post("/escalations/scan-overdue")
def scan_overdue_department_tasks(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create one durable deadline-breach escalation per overdue task."""
    if current_user.role != "system_admin":
        raise HTTPException(status_code=403, detail="Only system administrators can run the overdue-task escalation scan.")
    return _scan_overdue_department_tasks(db, actor=current_user)


@router.post("/internal/scan-overdue")
def run_scheduled_overdue_task_scan(
    db: Session = Depends(get_db),
    job_key: str | None = Header(default=None, alias="X-Task-Escalation-Key"),
):
    """Secret-protected entry point for an external scheduled job."""
    expected_key = os.getenv("TASK_ESCALATION_JOB_SECRET", "").strip()
    if not expected_key:
        raise HTTPException(
            status_code=503,
            detail="Task escalation scheduler is not configured on this backend.",
        )
    if not job_key or not hmac.compare_digest(job_key, expected_key):
        raise HTTPException(status_code=401, detail="Invalid scheduler credential.")

    # Reuse the same idempotent scan logic and audit as the manual System Admin action.
    return _scan_overdue_department_tasks(db, actor=None)


@router.get("/escalations")
def list_task_escalations(
    status: str | None = Query(default="open"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role not in {"system_admin", "department_admin"}:
        raise HTTPException(status_code=403, detail="Only system admins and department admins can view task escalations.")
    if status is not None and status not in {"open", "acknowledged", "resolved", "dismissed"}:
        raise HTTPException(status_code=422, detail="Invalid escalation status.")
    try:
        query = db.query(TaskEscalation)
        if current_user.role == "department_admin":
            department_id = _department_for_admin(db, current_user)
            tasks_owned_by_department = db.query(GrievanceTask.id).filter(
                GrievanceTask.department_id == department_id
            )
            tasks_transferred_through_department = db.query(
                TaskTransferHistory.task_id
            ).filter(or_(
                TaskTransferHistory.from_department_id == department_id,
                TaskTransferHistory.to_department_id == department_id,
            ))
            # Subqueries avoid a multi-table join with DISTINCT and keep the
            # department-scoped PostgreSQL query deterministic.
            query = query.filter(or_(
                TaskEscalation.task_id.in_(tasks_owned_by_department),
                TaskEscalation.task_id.in_(tasks_transferred_through_department),
            ))
        if status:
            query = query.filter(TaskEscalation.status == status)
        rows = query.order_by(TaskEscalation.detected_at.desc()).limit(200).all()
        return [_escalation_payload(db, row) for row in rows]
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception(
            "Unable to load task escalations for user_id=%s role=%s",
            current_user.id,
            current_user.role,
        )
        raise HTTPException(
            status_code=500,
            detail="Unable to load task escalations.",
        ) from exc


@router.post("/escalations/{escalation_id}/decision")
def decide_task_escalation(
    escalation_id: int,
    data: TaskEscalationDecisionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role != "system_admin":
        raise HTTPException(status_code=403, detail="Only a system admin can make the final ownership decision.")
    escalation = db.query(TaskEscalation).filter(
        TaskEscalation.id == escalation_id
    ).with_for_update().first()
    if not escalation:
        raise HTTPException(status_code=404, detail="Task escalation not found.")
    if escalation.status not in {"open", "acknowledged"}:
        raise HTTPException(status_code=409, detail="This escalation has already been closed.")

    task = _get_task(db, escalation.task_id, lock=True)
    final_department = _get_department(db, data.final_department_id)
    if task.status in {"completed", "cancelled"}:
        raise HTTPException(status_code=409, detail="This task is no longer eligible for an ownership change.")

    previous_department_id = task.department_id
    task.department_id = final_department.id
    task.assigned_officer_id = None
    task.is_transfer_locked = False
    task.transfer_locked_at = None
    task.transfer_locked_reason = None
    dependencies_complete = _dependencies_complete(db, task.id)
    # Keep an outstanding rework decision visible after senior ownership review.
    task.status = (
        "blocked" if not dependencies_complete
        else "rework_required" if task.status == "rework_required"
        else "ready"
    )

    escalation.status = "resolved"
    escalation.final_department_id = final_department.id
    escalation.decision_by_user_id = current_user.id
    escalation.decision_reason = data.decision_reason.strip()
    escalation.resolved_at = _now()
    _audit(db, task, current_user, "task_ownership_decided", {
        "escalation_id": escalation.id,
        "previous_department_id": previous_department_id,
        "final_department_id": final_department.id,
        "decision_reason": data.decision_reason.strip(),
    })
    _notify_department_admins(
        db, final_department.id, task,
        "Senior ownership decision recorded",
        f"Senior administration assigned task #{task.id} to your department. Review the task and continue its work.",
    )
    db.commit()
    db.refresh(escalation)
    return _escalation_payload(db, escalation)
