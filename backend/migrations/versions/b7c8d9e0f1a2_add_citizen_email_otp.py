"""Add short-lived citizen email OTP challenges."""

from alembic import op
import sqlalchemy as sa

revision = "b7c8d9e0f1a2"
down_revision = "e8f9a0b1c2d3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "citizen_email_otps",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("email", sa.String(length=150), nullable=False),
        sa.Column("otp_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("email", name="uq_citizen_email_otps_email"),
    )
    op.create_index("ix_citizen_email_otps_email", "citizen_email_otps", ["email"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_citizen_email_otps_email", table_name="citizen_email_otps")
    op.drop_table("citizen_email_otps")
