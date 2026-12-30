"""Add versioned policy configuration for Extension 01.

Revision ID: n4c5d6e7f8a9
Revises: m3b4c5d6e7f8
"""

from alembic import op
import sqlalchemy as sa


revision = "n4c5d6e7f8a9"
down_revision = "m3b4c5d6e7f8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "policy_versions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("version_code", sa.String(length=40), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="draft"),
        sa.Column("change_summary", sa.Text(), nullable=True),
        sa.Column("created_by_user_id", sa.Integer(), nullable=True),
        sa.Column("activated_by_user_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["activated_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.UniqueConstraint("version_code", name="uq_policy_versions_version_code"),
        sa.CheckConstraint(
            "status IN ('draft', 'active', 'archived')",
            name="ck_policy_versions_status",
        ),
    )
    op.create_index(
        "uq_policy_versions_single_active",
        "policy_versions",
        ["status"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )

    op.create_table(
        "policy_version_categories",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("policy_version_id", sa.Integer(), nullable=False),
        sa.Column("category_code", sa.String(length=20), nullable=False),
        sa.Column("category", sa.String(length=150), nullable=False),
        sa.Column("subcategory", sa.String(length=200), nullable=False),
        sa.Column("responsible_department_id", sa.Integer(), nullable=False),
        sa.Column("responsible_department", sa.String(length=150), nullable=False),
        sa.Column("default_assignee", sa.String(length=200), nullable=True),
        sa.Column("sla_days", sa.Integer(), nullable=False),
        sa.Column("sensitive", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("identity_hiding", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("default_priority", sa.String(length=20), nullable=False),
        sa.Column("auto_resolution_allowed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("policy_note", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["policy_version_id"], ["policy_versions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["category_code"], ["grievance_categories.category_code"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["responsible_department_id"], ["departments.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint(
            "policy_version_id", "category_code",
            name="uq_policy_version_categories_version_category",
        ),
        sa.CheckConstraint("sla_days > 0", name="ck_policy_version_categories_sla_positive"),
    )
    op.create_index(
        "ix_policy_version_categories_version_id",
        "policy_version_categories",
        ["policy_version_id"],
    )
    op.create_index(
        "ix_policy_version_categories_department_id",
        "policy_version_categories",
        ["responsible_department_id"],
    )

    op.create_table(
        "policy_form_fields",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("policy_version_id", sa.Integer(), nullable=False),
        sa.Column("category_code", sa.String(length=20), nullable=True),
        sa.Column("field_key", sa.String(length=80), nullable=False),
        sa.Column("label", sa.String(length=160), nullable=False),
        sa.Column("field_type", sa.String(length=30), nullable=False),
        sa.Column("placeholder", sa.String(length=255), nullable=True),
        sa.Column("helper_text", sa.Text(), nullable=True),
        sa.Column("is_required", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("validation_config", sa.JSON(), nullable=True),
        sa.Column("options", sa.JSON(), nullable=True),
        sa.Column("display_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["policy_version_id"], ["policy_versions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["policy_version_id", "category_code"],
            ["policy_version_categories.policy_version_id", "policy_version_categories.category_code"],
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "policy_version_id", "category_code", "field_key",
            name="uq_policy_form_fields_version_category_key",
        ),
        sa.CheckConstraint(
            "field_type IN ('text', 'textarea', 'number', 'date', 'select', 'multiselect', 'checkbox', 'file')",
            name="ck_policy_form_fields_type",
        ),
    )
    op.create_index(
        "ix_policy_form_fields_version_category",
        "policy_form_fields",
        ["policy_version_id", "category_code", "is_active"],
    )
    # PostgreSQL treats NULL values as distinct in ordinary unique constraints.
    # Enforce one global field key per policy version separately.
    op.create_index(
        "uq_policy_form_fields_global_key",
        "policy_form_fields",
        ["policy_version_id", "field_key"],
        unique=True,
        postgresql_where=sa.text("category_code IS NULL"),
    )

    op.add_column(
        "grievances",
        sa.Column("policy_version_id", sa.Integer(), nullable=True),
    )
    op.add_column(
        "grievances",
        sa.Column("custom_form_data", sa.JSON(), nullable=False, server_default=sa.text("'{}'::json")),
    )
    op.create_foreign_key(
        "fk_grievances_policy_version_id",
        "grievances",
        "policy_versions",
        ["policy_version_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_grievances_policy_version_id",
        "grievances",
        ["policy_version_id"],
    )

    # Preserve the current category master as the first active policy snapshot.
    # Legacy grievances remain NULL because their exact historical policy version
    # cannot be proven from the existing data.
    bind = op.get_bind()
    policy_version_id = bind.execute(
        sa.text(
            "INSERT INTO policy_versions "
            "(version_code, name, description, status, change_summary, activated_at) "
            "VALUES (:code, :name, :description, 'active', :summary, now()) "
            "RETURNING id"
        ),
        {
            "code": "POLICY-V1",
            "name": "Initial policy baseline",
            "description": "Snapshot of the existing grievance category master at Extension 01 rollout.",
            "summary": "Initial version created from existing grievance_categories; no legacy grievance deadlines or routing were changed.",
        },
    ).scalar_one()

    bind.execute(
        sa.text(
            """
            INSERT INTO policy_version_categories (
                policy_version_id, category_code, category, subcategory,
                responsible_department_id, responsible_department, default_assignee,
                sla_days, sensitive, identity_hiding, default_priority,
                auto_resolution_allowed, policy_note
            )
            SELECT
                :policy_version_id, category_code, category, subcategory,
                responsible_department_id, responsible_department, default_assignee,
                sla_days, COALESCE(sensitive, false), COALESCE(identity_hiding, false),
                default_priority, COALESCE(auto_resolution_allowed, false), policy_note
            FROM grievance_categories
            """
        ),
        {"policy_version_id": policy_version_id},
    )


def downgrade() -> None:
    op.drop_column("grievances", "custom_form_data")
    op.drop_index("ix_grievances_policy_version_id", table_name="grievances")
    op.drop_constraint(
        "fk_grievances_policy_version_id",
        "grievances",
        type_="foreignkey",
    )
    op.drop_column("grievances", "policy_version_id")

    op.drop_index("uq_policy_form_fields_global_key", table_name="policy_form_fields")
    op.drop_index("ix_policy_form_fields_version_category", table_name="policy_form_fields")
    op.drop_table("policy_form_fields")

    op.drop_index("ix_policy_version_categories_department_id", table_name="policy_version_categories")
    op.drop_index("ix_policy_version_categories_version_id", table_name="policy_version_categories")
    op.drop_table("policy_version_categories")

    op.drop_index("uq_policy_versions_single_active", table_name="policy_versions")
    op.drop_table("policy_versions")
