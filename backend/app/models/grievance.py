from sqlalchemy import Column, Integer, String, Text, Boolean, DateTime, ForeignKey, JSON, Float
from pgvector.sqlalchemy import Vector
from sqlalchemy.sql import func
from app.database import Base


class Grievance(Base):
    __tablename__ = "grievances"

    id = Column(Integer, primary_key=True, index=True)
    citizen_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    title = Column(String(200), nullable=False)
    description = Column(Text, nullable=False)
    category_code = Column(String(20), nullable=True)
    # Nullable for legacy grievances whose exact policy version is unknown.
    policy_version_id = Column(Integer, ForeignKey("policy_versions.id", ondelete="SET NULL"), nullable=True, index=True)
    location = Column(String(255), nullable=True)
    # Optional GPS coordinates supplied by the citizen/device. Text location
    # remains supported for existing clients and records.
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    # Active-case vector is separate from historical grievance embeddings.
    incident_embedding = Column(Vector(768), nullable=True)
    incident_embedding_model = Column(String(100), nullable=True)
    # Snapshot the official category SLA at submission; later category edits do not move this deadline.
    sla_days_snapshot = Column(Integer, nullable=True)
    sla_due_at = Column(DateTime(timezone=True), nullable=True, index=True)
    status = Column(String(30), default="submitted")
    priority = Column(String(20), default="medium")
    is_sensitive = Column(Boolean, default=False)
    requires_human_review = Column(Boolean, default=False, nullable=False)
    identity_hiding = Column(Boolean, default=False, nullable=False)
    department_id = Column(Integer, ForeignKey("departments.id"), nullable=True)
    assigned_officer_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    ai_review_data = Column(JSON, nullable=True)
    # Citizen-provided values for versioned, policy-defined form fields.
    custom_form_data = Column(JSON, nullable=False, default=dict, server_default="{}")
    reviewed_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)
    review_note = Column(Text, nullable=True)
    # System Admin review ownership and append-only review audit events.
    review_assigned_to_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    review_assigned_at = Column(DateTime(timezone=True), nullable=True)
    review_stage = Column(String(30), nullable=False, default="queued", server_default="queued")
    review_history = Column(JSON, nullable=False, default=list, server_default="[]")
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    @property
    def incident_clustering(self) -> dict | None:
        """Expose the persisted clustering outcome in grievance API responses."""
        review_data = self.ai_review_data or {}
        result = review_data.get("incident_clustering")
        return result if isinstance(result, dict) else None
