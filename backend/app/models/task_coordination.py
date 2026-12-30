"""Database models for multi-department grievance task coordination."""

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.sql import func

from app.database import Base


class GrievanceTask(Base):
    """A department-owned unit of work linked to one parent grievance."""

    __tablename__ = "grievance_tasks"
    __table_args__ = (
        CheckConstraint(
            "status IN ('blocked', 'ready', 'in_progress', 'awaiting_department', 'rework_required', 'completed', 'cancelled')",
            name="ck_grievance_tasks_status",
        ),
        CheckConstraint(
            "priority IN ('low', 'medium', 'high', 'critical')",
            name="ck_grievance_tasks_priority",
        ),
        CheckConstraint(
            "progress_revision >= 0",
            name="ck_grievance_tasks_progress_revision",
        ),
    )

    id = Column(Integer, primary_key=True)
    grievance_id = Column(
        Integer,
        ForeignKey("grievances.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    # Immutable provenance pointer to the policy version attached to the
    # parent grievance when this task was created. Nullable for legacy cases.
    policy_version_id = Column(
        Integer,
        ForeignKey("policy_versions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    title = Column(String(200), nullable=False)
    description = Column(Text, nullable=True)

    # department_id is the current operational owner of this task.
    department_id = Column(
        Integer,
        ForeignKey("departments.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    assigned_officer_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    created_by_user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    deadline = Column(DateTime(timezone=True), nullable=False, index=True)
    status = Column(
        String(20),
        nullable=False,
        default="ready",
        server_default="ready",
        index=True,
    )
    priority = Column(
        String(20),
        nullable=False,
        default="medium",
        server_default="medium",
    )
    required_for_closure = Column(
        Boolean,
        nullable=False,
        default=True,
        server_default="true",
    )

    completion_note = Column(Text, nullable=True)
    completion_evidence = Column(JSON, nullable=True)
    # Officer submission is distinct from department-approved completion.
    completion_submitted_at = Column(DateTime(timezone=True), nullable=True)
    completion_submitted_by_user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    completed_at = Column(DateTime(timezone=True), nullable=True)
    completed_by_user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    department_review_note = Column(Text, nullable=True)
    department_reviewed_at = Column(DateTime(timezone=True), nullable=True)
    department_reviewed_by_user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Increment only when meaningful work progress is recorded. Transfer-loop
    # detection compares this revision with the snapshot on transfer history.
    progress_revision = Column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )
    last_progress_at = Column(DateTime(timezone=True), nullable=True)

    is_transfer_locked = Column(
        Boolean,
        nullable=False,
        default=False,
        server_default="false",
    )
    transfer_locked_at = Column(DateTime(timezone=True), nullable=True)
    transfer_locked_reason = Column(Text, nullable=True)

    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class TaskDependency(Base):
    """A prerequisite relationship: task_id waits for depends_on_task_id."""

    __tablename__ = "task_dependencies"
    __table_args__ = (
        UniqueConstraint(
            "task_id",
            "depends_on_task_id",
            name="uq_task_dependencies_pair",
        ),
        CheckConstraint(
            "task_id <> depends_on_task_id",
            name="ck_task_dependencies_not_self",
        ),
    )

    id = Column(Integer, primary_key=True)
    task_id = Column(
        Integer,
        ForeignKey("grievance_tasks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    depends_on_task_id = Column(
        Integer,
        ForeignKey("grievance_tasks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    created_by_user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class TaskTransferHistory(Base):
    """Append-only record of every department-to-department task hand-off."""

    __tablename__ = "task_transfer_history"
    __table_args__ = (
        CheckConstraint(
            "from_department_id <> to_department_id",
            name="ck_task_transfer_history_different_departments",
        ),
        CheckConstraint(
            "progress_revision_at_transfer >= 0",
            name="ck_task_transfer_history_progress_revision",
        ),
    )

    id = Column(Integer, primary_key=True)
    task_id = Column(
        Integer,
        ForeignKey("grievance_tasks.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    from_department_id = Column(
        Integer,
        ForeignKey("departments.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    to_department_id = Column(
        Integer,
        ForeignKey("departments.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    transferred_by_user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    transfer_reason = Column(Text, nullable=False)
    progress_revision_at_transfer = Column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class TaskEscalation(Base):
    """A reviewable escalation, including hand-off loops and ownership disputes."""

    __tablename__ = "task_escalations"
    __table_args__ = (
        CheckConstraint(
            "escalation_type IN "
            "('handoff_loop', 'ownership_dispute', 'deadline_breach', "
            "'dependency_blocked', 'manual')",
            name="ck_task_escalations_type",
        ),
        CheckConstraint(
            "status IN ('open', 'acknowledged', 'resolved', 'dismissed')",
            name="ck_task_escalations_status",
        ),
    )

    id = Column(Integer, primary_key=True)
    task_id = Column(
        Integer,
        ForeignKey("grievance_tasks.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    escalation_type = Column(String(30), nullable=False)
    reason = Column(Text, nullable=False)
    # Snapshot of the department transfer path at detection time.
    transfer_path = Column(
        JSON,
        nullable=False,
        default=list,
        server_default="[]",
    )
    status = Column(
        String(20),
        nullable=False,
        default="open",
        server_default="open",
        index=True,
    )

    # The reviewer is an existing authorized user. Role/permission checks are
    # enforced by the API; this schema does not introduce a new user role.
    assigned_to_user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    decision_by_user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    final_department_id = Column(
        Integer,
        ForeignKey("departments.id", ondelete="RESTRICT"),
        nullable=True,
    )
    decision_reason = Column(Text, nullable=True)

    detected_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    resolved_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
