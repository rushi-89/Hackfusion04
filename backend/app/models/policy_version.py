from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.sql import func

from app.database import Base


class PolicyVersion(Base):
    __tablename__ = "policy_versions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('draft', 'active', 'archived')",
            name="ck_policy_versions_status",
        ),
        Index(
            "uq_policy_versions_single_active",
            "status",
            unique=True,
            postgresql_where=(Column("status", String(20)) == "active"),
        ),
    )

    id = Column(Integer, primary_key=True)
    version_code = Column(String(40), nullable=False)
    name = Column(String(160), nullable=False)
    description = Column(Text, nullable=True)
    status = Column(String(20), nullable=False, server_default="draft")
    change_summary = Column(Text, nullable=True)
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    activated_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    activated_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint("version_code", name="uq_policy_versions_version_code"),
        CheckConstraint(
            "status IN ('draft', 'active', 'archived')",
            name="ck_policy_versions_status",
        ),
        Index(
            "uq_policy_versions_single_active",
            "status",
            unique=True,
            postgresql_where=__import__("sqlalchemy").text("status = 'active'"),
        ),
    )


class PolicyVersionCategory(Base):
    __tablename__ = "policy_version_categories"
    __table_args__ = (
        UniqueConstraint(
            "policy_version_id",
            "category_code",
            name="uq_policy_version_categories_version_category",
        ),
        CheckConstraint("sla_days > 0", name="ck_policy_version_categories_sla_positive"),
        Index("ix_policy_version_categories_version_id", "policy_version_id"),
        Index("ix_policy_version_categories_department_id", "responsible_department_id"),
    )

    id = Column(Integer, primary_key=True)
    policy_version_id = Column(
        Integer, ForeignKey("policy_versions.id", ondelete="CASCADE"), nullable=False
    )
    category_code = Column(
        String(20), ForeignKey("grievance_categories.category_code", ondelete="RESTRICT"),
        nullable=False,
    )
    category = Column(String(150), nullable=False)
    subcategory = Column(String(200), nullable=False)
    responsible_department_id = Column(
        Integer, ForeignKey("departments.id", ondelete="RESTRICT"), nullable=False
    )
    responsible_department = Column(String(150), nullable=False)
    default_assignee = Column(String(200), nullable=True)
    sla_days = Column(Integer, nullable=False)
    sensitive = Column(Boolean, nullable=False, server_default="false")
    identity_hiding = Column(Boolean, nullable=False, server_default="false")
    default_priority = Column(String(20), nullable=False)
    auto_resolution_allowed = Column(Boolean, nullable=False, server_default="false")
    policy_note = Column(Text, nullable=True)


class PolicyFormField(Base):
    __tablename__ = "policy_form_fields"
    __table_args__ = (
        ForeignKeyConstraint(
            ["policy_version_id", "category_code"],
            [
                "policy_version_categories.policy_version_id",
                "policy_version_categories.category_code",
            ],
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "policy_version_id",
            "category_code",
            "field_key",
            name="uq_policy_form_fields_version_category_key",
        ),
        CheckConstraint(
            "field_type IN ('text', 'textarea', 'number', 'date', 'select', "
            "'multiselect', 'checkbox', 'file')",
            name="ck_policy_form_fields_type",
        ),
        Index(
            "ix_policy_form_fields_version_category",
            "policy_version_id",
            "category_code",
            "is_active",
        ),
    )

    id = Column(Integer, primary_key=True)
    policy_version_id = Column(
        Integer, ForeignKey("policy_versions.id", ondelete="CASCADE"), nullable=False
    )
    category_code = Column(String(20), nullable=True)
    field_key = Column(String(80), nullable=False)
    label = Column(String(160), nullable=False)
    field_type = Column(String(30), nullable=False)
    placeholder = Column(String(255), nullable=True)
    helper_text = Column(Text, nullable=True)
    is_required = Column(Boolean, nullable=False, server_default="false")
    validation_config = Column(JSON, nullable=True)
    options = Column(JSON, nullable=True)
    display_order = Column(Integer, nullable=False, server_default="0")
    is_active = Column(Boolean, nullable=False, server_default="true")
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
