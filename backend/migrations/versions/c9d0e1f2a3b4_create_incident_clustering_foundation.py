"""Create incident clustering foundation and active grievance vectors.

Revision ID: c9d0e1f2a3b4
Revises: b8c9d0e1f2a3, f1a2b3c4d5e6
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector


revision: str = "c9d0e1f2a3b4"
down_revision: Union[str, Sequence[str], None] = (
    "b8c9d0e1f2a3",
    "f1a2b3c4d5e6",
)
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("grievances", sa.Column("latitude", sa.Float(), nullable=True))
    op.add_column("grievances", sa.Column("longitude", sa.Float(), nullable=True))
    op.add_column("grievances", sa.Column("incident_embedding", Vector(768), nullable=True))
    op.add_column("grievances", sa.Column("incident_embedding_model", sa.String(length=100), nullable=True))

    op.create_table(
        "incidents",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("incident_code", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("category_code", sa.String(length=20), nullable=True),
        sa.Column("department_id", sa.Integer(), sa.ForeignKey("departments.id"), nullable=True),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="open"),
        sa.Column("latitude", sa.Float(), nullable=True),
        sa.Column("longitude", sa.Float(), nullable=True),
        sa.Column("location_label", sa.String(length=255), nullable=True),
        sa.Column("embedding", Vector(768), nullable=True),
        sa.Column("embedding_model", sa.String(length=100), nullable=True),
        sa.Column("first_reported_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("last_reported_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint(
            "status IN ('open', 'investigating', 'in_progress', 'resolved', 'closed')",
            name="ck_incidents_status",
        ),
        sa.UniqueConstraint("incident_code", name="uq_incidents_incident_code"),
    )
    op.create_index("ix_incidents_incident_code", "incidents", ["incident_code"])
    op.create_index("ix_incidents_department_id", "incidents", ["department_id"])

    op.create_table(
        "incident_grievances",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("incident_id", sa.Integer(), sa.ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("grievance_id", sa.Integer(), sa.ForeignKey("grievances.id", ondelete="CASCADE"), nullable=False),
        sa.Column("semantic_score", sa.Float(), nullable=True),
        sa.Column("distance_meters", sa.Float(), nullable=True),
        sa.Column("time_delta_seconds", sa.Integer(), nullable=True),
        sa.Column("match_score", sa.Float(), nullable=True),
        sa.Column("match_method", sa.String(length=40), nullable=False, server_default="multi_factor"),
        sa.Column("link_status", sa.String(length=20), nullable=False, server_default="confirmed"),
        sa.Column("linked_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint(
            "link_status IN ('suggested', 'confirmed', 'rejected')",
            name="ck_incident_grievances_link_status",
        ),
        sa.UniqueConstraint("grievance_id", name="uq_incident_grievances_grievance_id"),
        sa.UniqueConstraint("incident_id", "grievance_id", name="uq_incident_grievance_pair"),
    )
    op.create_index("ix_incident_grievances_incident_id", "incident_grievances", ["incident_id"])
    op.create_index("ix_incident_grievances_grievance_id", "incident_grievances", ["grievance_id"])

    op.create_table(
        "incident_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("incident_id", sa.Integer(), sa.ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("actor_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("event_type", sa.String(length=40), nullable=False),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("message", sa.String(length=1000), nullable=False),
        sa.Column("metadata_json", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.create_index("ix_incident_events_incident_id", "incident_events", ["incident_id"])

    op.create_index(
        "ix_grievances_incident_embedding_hnsw",
        "grievances",
        ["incident_embedding"],
        unique=False,
        postgresql_using="hnsw",
        postgresql_ops={"incident_embedding": "vector_cosine_ops"},
    )


def downgrade() -> None:
    op.drop_index("ix_grievances_incident_embedding_hnsw", table_name="grievances")
    op.drop_index("ix_incident_events_incident_id", table_name="incident_events")
    op.drop_table("incident_events")
    op.drop_index("ix_incident_grievances_grievance_id", table_name="incident_grievances")
    op.drop_index("ix_incident_grievances_incident_id", table_name="incident_grievances")
    op.drop_table("incident_grievances")
    op.drop_index("ix_incidents_department_id", table_name="incidents")
    op.drop_index("ix_incidents_incident_code", table_name="incidents")
    op.drop_table("incidents")
    op.drop_column("grievances", "incident_embedding_model")
    op.drop_column("grievances", "incident_embedding")
    op.drop_column("grievances", "longitude")
    op.drop_column("grievances", "latitude")
