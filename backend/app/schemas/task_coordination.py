"""Request schemas for department task coordination."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class GrievanceTaskCreate(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    department_id: int = Field(gt=0)
    deadline: datetime
    priority: Literal["low", "medium", "high", "critical"] = "medium"
    required_for_closure: bool = True
    assigned_officer_id: int | None = Field(default=None, gt=0)
    dependency_task_ids: list[int] = Field(default_factory=list, max_length=20)

    @field_validator("deadline")
    @classmethod
    def deadline_must_include_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Deadline must include a timezone, for example +05:30 or Z.")
        return value


class TaskDependencyCreate(BaseModel):
    depends_on_task_id: int = Field(gt=0)


class TaskAssignmentRequest(BaseModel):
    officer_id: int = Field(gt=0)


class TaskProgressRequest(BaseModel):
    note: str = Field(min_length=5, max_length=5000)
    evidence: list[dict[str, Any]] = Field(default_factory=list, max_length=10)

    @field_validator("note")
    @classmethod
    def progress_note_must_not_be_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 5:
            raise ValueError("Please provide at least 5 characters of meaningful progress.")
        return cleaned


class TaskCompletionRequest(BaseModel):
    completion_note: str = Field(min_length=10, max_length=5000)
    evidence: list[dict[str, Any]] = Field(default_factory=list, max_length=10)

    @field_validator("completion_note")
    @classmethod
    def completion_note_must_not_be_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 10:
            raise ValueError("Please provide at least 10 characters describing the completed work.")
        return cleaned


class TaskTransferRequest(BaseModel):
    to_department_id: int = Field(gt=0)
    reason: str = Field(min_length=10, max_length=2000)

    @field_validator("reason")
    @classmethod
    def transfer_reason_must_not_be_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 10:
            raise ValueError("Please provide a meaningful transfer reason.")
        return cleaned


class GrievanceTransferRequest(BaseModel):
    to_department_id: int = Field(gt=0)
    reason: str = Field(min_length=10, max_length=2000)

    @field_validator("reason")
    @classmethod
    def transfer_reason_must_not_be_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 10:
            raise ValueError("Please provide a meaningful transfer reason.")
        return cleaned


class TaskEscalationDecisionRequest(BaseModel):
    final_department_id: int = Field(gt=0)
    decision_reason: str = Field(min_length=10, max_length=3000)

    @field_validator("decision_reason")
    @classmethod
    def decision_reason_must_not_be_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 10:
            raise ValueError("Please provide a decision reason of at least 10 characters.")
        return cleaned


class TaskDepartmentReviewRequest(BaseModel):
    review_note: str | None = Field(default=None, max_length=2000)

    @field_validator("review_note")
    @classmethod
    def review_note_must_not_be_blank(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None
