"""Repair policy form schema additions missing from the initial rollout.

Revision ID: o5d6e7f8a9b0
Revises: n4c5d6e7f8a9
"""

from alembic import op
import sqlalchemy as sa


revision = "o5d6e7f8a9b0"
down_revision = "n4c5d6e7f8a9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # The initial rollout may already exist on databases where these two
    # additions were not applied. Keep this migration narrowly additive.
    op.add_column(
        "grievances",
        sa.Column(
            "custom_form_data",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'::json"),
        ),
    )
    op.create_index(
        "uq_policy_form_fields_global_key",
        "policy_form_fields",
        ["policy_version_id", "field_key"],
        unique=True,
        postgresql_where=sa.text("category_code IS NULL"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_policy_form_fields_global_key",
        table_name="policy_form_fields",
    )
    op.drop_column("grievances", "custom_form_data")
