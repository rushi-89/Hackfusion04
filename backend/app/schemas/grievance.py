from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field


class GrievanceCreate(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=10, max_length=10000)
    location: str = Field(min_length=2, max_length=255)
    confirmed_category_code: str | None = Field(default=None, min_length=2, max_length=30)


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
