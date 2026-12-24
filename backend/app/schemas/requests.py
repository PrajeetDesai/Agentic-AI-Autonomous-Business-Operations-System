"""Request bodies for task, email, workflow, approval, report, agent, settings and integration endpoints."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.common import to_naive_utc, validate_email_address

PriorityLiteral = Literal["low", "medium", "high", "critical"]
StatusLiteral = Literal["todo", "in_progress", "review", "done", "cancelled"]


def _clean_tags(tags: Optional[list[str]]) -> Optional[list[str]]:
    if tags is None:
        return None
    cleaned = []
    for tag in tags:
        tag = str(tag).strip().lower()[:30]
        if tag and tag not in cleaned:
            cleaned.append(tag)
    return cleaned[:10]


# --------------------------------------------------------------------------- tasks
class TaskCreate(BaseModel):
    title: str = Field(min_length=3, max_length=255)
    description: Optional[str] = Field(default="", max_length=5000)
    due_date: Optional[datetime] = None
    base_priority: PriorityLiteral = "medium"
    assignee_id: Optional[int] = None
    department_id: Optional[int] = None
    tags: Optional[list[str]] = None
    estimated_hours: Optional[float] = Field(default=None, ge=0, le=1000)
    force: bool = False

    @field_validator("due_date", mode="before")
    @classmethod
    def _due(cls, v):
        return to_naive_utc(v)

    @field_validator("title")
    @classmethod
    def _title(cls, v: str) -> str:
        v = " ".join(v.split())
        if len(v) < 3:
            raise ValueError("Title must be at least 3 characters")
        return v

    @field_validator("tags")
    @classmethod
    def _tags(cls, v):
        return _clean_tags(v)


class TaskUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=3, max_length=255)
    description: Optional[str] = Field(default=None, max_length=5000)
    status: Optional[StatusLiteral] = None
    base_priority: Optional[PriorityLiteral] = None
    due_date: Optional[datetime] = None
    assignee_id: Optional[int] = None
    department_id: Optional[int] = None
    tags: Optional[list[str]] = None
    estimated_hours: Optional[float] = Field(default=None, ge=0, le=1000)

    @field_validator("due_date", mode="before")
    @classmethod
    def _due(cls, v):
        return to_naive_utc(v)

    @field_validator("tags")
    @classmethod
    def _tags(cls, v):
        return _clean_tags(v)


class CommentCreate(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


class AssignRequest(BaseModel):
    assignee_id: Optional[int] = None
    department_id: Optional[int] = None
    auto: bool = False

    @model_validator(mode="after")
    def _something(self):
        if not self.auto and self.assignee_id is None and self.department_id is None:
            raise ValueError("Provide an assignee, a department, or set auto=true")
        return self


class DuplicateCheck(BaseModel):
    title: str = Field(min_length=3, max_length=255)
    description: Optional[str] = Field(default="", max_length=5000)
    exclude_id: Optional[int] = None


# --------------------------------------------------------------------------- emails
class EmailCreate(BaseModel):
    sender_email: str
    sender_name: Optional[str] = Field(default="", max_length=150)
    subject: str = Field(min_length=1, max_length=500)
    body: str = Field(min_length=1, max_length=100_000)
    received_at: Optional[datetime] = None
    process_now: bool = True

    @field_validator("sender_email")
    @classmethod
    def _email(cls, v: str) -> str:
        return validate_email_address(v)

    @field_validator("received_at", mode="before")
    @classmethod
    def _received(cls, v):
        return to_naive_utc(v)


class EmailProcessRequest(BaseModel):
    email_ids: Optional[list[int]] = None
    create_tasks: bool = True


class ReplyRequest(BaseModel):
    body: str = Field(min_length=5, max_length=20_000)
    subject: Optional[str] = Field(default=None, max_length=500)


class ReplyDraftUpdate(BaseModel):
    body: str = Field(min_length=1, max_length=20_000)


class MeetingRequest(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    start: datetime
    duration_minutes: int = Field(default=30, ge=15, le=480)
    attendees: list[str] = Field(default_factory=list)

    @field_validator("start", mode="before")
    @classmethod
    def _start(cls, v):
        value = to_naive_utc(v)
        if value is None:
            raise ValueError("Start time is required")
        return value

    @field_validator("attendees")
    @classmethod
    def _attendees(cls, v: list[str]) -> list[str]:
        return [validate_email_address(a) for a in v][:20]


# --------------------------------------------------------------------------- documents
class DocumentTaskRequest(BaseModel):
    action_indexes: Optional[list[int]] = None


# --------------------------------------------------------------------------- workflows
class WorkflowStepIn(BaseModel):
    id: Optional[str] = Field(default=None, max_length=40)
    type: str = Field(min_length=2, max_length=60)
    name: Optional[str] = Field(default=None, max_length=150)
    params: dict[str, Any] = Field(default_factory=dict)
    condition: Optional[dict[str, Any]] = None
    enabled: bool = True
    requires_approval: bool = False
    on_reject: Literal["skip", "cancel"] = "skip"


class WorkflowIn(BaseModel):
    name: str = Field(min_length=3, max_length=150)
    description: Optional[str] = Field(default="", max_length=2000)
    is_active: bool = True
    trigger_type: Literal["manual", "event", "schedule"] = "manual"
    trigger_event: Optional[str] = None
    schedule_interval_minutes: Optional[int] = Field(default=None, ge=5, le=60 * 24 * 31)
    condition_match: Literal["all", "any"] = "all"
    conditions: list[dict[str, Any]] = Field(default_factory=list)
    steps: list[WorkflowStepIn] = Field(min_length=1, max_length=20)
    max_retries: int = Field(default=2, ge=0, le=10)
    retry_delay_seconds: int = Field(default=30, ge=1, le=3600)

    @model_validator(mode="after")
    def _trigger(self):
        if self.trigger_type == "event" and not self.trigger_event:
            raise ValueError("Event-triggered workflows need a trigger_event")
        if self.trigger_type == "schedule" and not self.schedule_interval_minutes:
            raise ValueError("Scheduled workflows need schedule_interval_minutes")
        return self


class WorkflowRunRequest(BaseModel):
    context: dict[str, Any] = Field(default_factory=dict)


# --------------------------------------------------------------------------- approvals / agents / reports
class DecisionRequest(BaseModel):
    note: Optional[str] = Field(default=None, max_length=1000)


class AgentRunRequest(BaseModel):
    payload: dict[str, Any] = Field(default_factory=dict)


class OrchestrateRequest(BaseModel):
    goal: Literal["full_cycle", "process_inbox", "process_documents", "prioritize", "daily_report",
                  "health_check"] = "full_cycle"
    include_report: bool = False
    report_type: Literal["daily", "weekly", "monthly"] = "daily"


class ReportGenerateRequest(BaseModel):
    report_type: Literal["daily", "weekly", "monthly", "department", "employee", "agent", "workflow"] = "daily"


# --------------------------------------------------------------------------- settings & integrations
class SettingsUpdate(BaseModel):
    values: dict[str, Any] = Field(min_length=1)


class IntegrationConnect(BaseModel):
    mode: Literal["mock", "live"] = "mock"


class IntegrationAccessMode(BaseModel):
    access_mode: Literal["read_only", "read_write"]
