from datetime import datetime
from typing import Any
from pydantic import BaseModel, ConfigDict, Field


class GrievanceCreate(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=10, max_length=10000)
    location: str = Field(min_length=2, max_length=255)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    category_code: str | None = Field(default=None, min_length=2, max_length=20)
    urgency: str | None = Field(default=None, pattern="^(low|medium|high|critical)$")
    custom_form_data: dict[str, Any] = Field(default_factory=dict)


class GrievanceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    citizen_id: int
    title: str
    description: str
    category_code: str | None = None
    location: str | None = None
    status: str
    priority: str
    is_sensitive: bool
    requires_human_review: bool
    identity_hiding: bool
    department_id: int | None = None
    assigned_officer_id: int | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    reviewed_at: datetime | None = None
    sla_due_at: datetime | None = None
    sla_days_snapshot: int | None = None
    incident_clustering: dict[str, Any] | None = None
