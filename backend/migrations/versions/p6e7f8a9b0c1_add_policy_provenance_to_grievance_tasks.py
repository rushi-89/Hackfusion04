"""Add policy-version provenance to departmental tasks.

Revision ID: p6e7f8a9b0c1
Revises: o5d6e7f8a9b0
"""

from alembic import op
import sqlalchemy as sa


revision = "p6e7f8a9b0c1"
down_revision = "o5d6e7f8a9b0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "grievance_tasks",
        sa.Column("policy_version_id", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "fk_grievance_tasks_policy_version_id",
        "grievance_tasks",
        "policy_versions",
        ["policy_version_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_grievance_tasks_policy_version_id",
        "grievance_tasks",
        ["policy_version_id"],
        unique=False,
    )
    # Backfill only from the parent grievance's recorded policy version.
    # Historical grievances with unknown policy provenance remain NULL.
    op.execute(
        """
        UPDATE grievance_tasks AS task
        SET policy_version_id = grievance.policy_version_id
        FROM grievances AS grievance
        WHERE grievance.id = task.grievance_id
          AND grievance.policy_version_id IS NOT NULL
        """
    )


def downgrade() -> None:
    op.drop_index(
        "ix_grievance_tasks_policy_version_id",
        table_name="grievance_tasks",
    )
    op.drop_constraint(
        "fk_grievance_tasks_policy_version_id",
        "grievance_tasks",
        type_="foreignkey",
    )
    op.drop_column("grievance_tasks", "policy_version_id")
