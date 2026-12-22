from sqlalchemy import (
    Boolean, CheckConstraint, Column, DateTime, Float, ForeignKey, Integer,
    String, Text, UniqueConstraint,
)
from sqlalchemy.sql import func
from pgvector.sqlalchemy import Vector

from app.database import Base


class Incident(Base):
    """Shared real-world event; citizen grievances remain separate records."""

    __tablename__ = "incidents"
    __table_args__ = (
        CheckConstraint(
            "status IN ('open', 'investigating', 'in_progress', 'resolved', 'closed')",
            name="ck_incidents_status",
        ),
    )

    id = Column(Integer, primary_key=True)
    incident_code = Column(String(32), nullable=False, unique=True, index=True)
    title = Column(String(200), nullable=False)
    summary = Column(Text, nullable=True)
    category_code = Column(String(20), nullable=True)
    department_id = Column(Integer, ForeignKey("departments.id"), nullable=True, index=True)
    status = Column(String(30), nullable=False, default="open", server_default="open")
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    location_label = Column(String(255), nullable=True)
    embedding = Column(Vector(768), nullable=True)
    embedding_model = Column(String(100), nullable=True)
    first_reported_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    last_reported_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class IncidentGrievance(Base):
    """One-to-one link: a grievance can belong to at most one root incident."""

    __tablename__ = "incident_grievances"
    __table_args__ = (
        UniqueConstraint("grievance_id", name="uq_incident_grievances_grievance_id"),
        UniqueConstraint("incident_id", "grievance_id", name="uq_incident_grievance_pair"),
        CheckConstraint(
            "link_status IN ('suggested', 'confirmed', 'rejected')",
            name="ck_incident_grievances_link_status",
        ),
    )

    id = Column(Integer, primary_key=True)
    incident_id = Column(Integer, ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False, index=True)
    grievance_id = Column(Integer, ForeignKey("grievances.id", ondelete="CASCADE"), nullable=False, index=True)
    semantic_score = Column(Float, nullable=True)
    distance_meters = Column(Float, nullable=True)
    time_delta_seconds = Column(Integer, nullable=True)
    match_score = Column(Float, nullable=True)
    match_method = Column(String(40), nullable=False, default="multi_factor")
    link_status = Column(String(20), nullable=False, default="confirmed", server_default="confirmed")
    linked_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class IncidentEvent(Base):
    """Auditable shared incident updates; fan-out to citizens is separate."""

    __tablename__ = "incident_events"

    id = Column(Integer, primary_key=True)
    incident_id = Column(Integer, ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False, index=True)
    actor_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    event_type = Column(String(40), nullable=False)
    title = Column(String(160), nullable=False)
    message = Column(String(1000), nullable=False)
    metadata_json = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
