"""Pydantic schemas that validate every structured AI output.

Constraints are enforced with validators (clamping / normalising) rather than JSON-schema
keywords so the schemas stay compatible with every provider's structured-output mode.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

from app.core.constants import AGENT_KEYS

PriorityLiteral = Literal["low", "medium", "high", "critical"]
SentimentLiteral = Literal["positive", "neutral", "negative"]
EmailCategoryLiteral = Literal[
    "request", "support", "finance", "meeting", "sales", "hr",
    "legal", "information", "marketing", "spam", "other",
]
DocumentTypeLiteral = Literal[
    "invoice", "contract", "report", "proposal", "policy",
    "request", "meeting_notes", "spreadsheet", "other",
]


def _normalise_date(value: Optional[str]) -> Optional[str]:
    """Accept YYYY-MM-DD or full ISO timestamps; return YYYY-MM-DD or None."""
    if value in (None, "", "null", "none", "None"):
        return None
    if isinstance(value, (datetime, date)):
        return value.strftime("%Y-%m-%d")
    text = str(value).strip()
    for parser in (lambda t: datetime.fromisoformat(t.replace("Z", "+00:00")), lambda t: datetime.strptime(t, "%Y-%m-%d")):
        try:
            return parser(text).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def _clip(text: str, limit: int) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


class Deadline(BaseModel):
    description: str
    due_date: Optional[str] = Field(default=None, description="ISO date YYYY-MM-DD")

    @field_validator("due_date", mode="before")
    @classmethod
    def _date(cls, v):
        return _normalise_date(v)

    @field_validator("description")
    @classmethod
    def _desc(cls, v: str) -> str:
        return _clip(v, 300)


class ActionItem(BaseModel):
    title: str = Field(description="Short imperative task title")
    description: str = ""
    due_date: Optional[str] = Field(default=None, description="ISO date YYYY-MM-DD")
    priority: PriorityLiteral = "medium"

    @field_validator("due_date", mode="before")
    @classmethod
    def _date(cls, v):
        return _normalise_date(v)

    @field_validator("title")
    @classmethod
    def _title(cls, v: str) -> str:
        v = _clip(v, 140)
        if len(v) < 3:
            raise ValueError("Action item title too short")
        return v[0].upper() + v[1:]

    @field_validator("description")
    @classmethod
    def _description(cls, v: str) -> str:
        return _clip(v, 1000)


class EmailAnalysis(BaseModel):
    category: EmailCategoryLiteral
    is_urgent: bool
    urgency_score: int = Field(description="0-100")
    urgency_reason: str = ""
    summary: str
    action_items: list[ActionItem] = Field(default_factory=list)
    deadlines: list[Deadline] = Field(default_factory=list)
    sentiment: SentimentLiteral = "neutral"
    suggested_department: Optional[str] = None
    requires_action: bool = False
    reply_draft: str = ""

    @field_validator("urgency_score", mode="before")
    @classmethod
    def _score(cls, v) -> int:
        try:
            return max(0, min(100, int(float(v))))
        except (TypeError, ValueError):
            return 0

    @field_validator("summary")
    @classmethod
    def _summary(cls, v: str) -> str:
        return _clip(v, 1200)

    @field_validator("action_items")
    @classmethod
    def _limit_actions(cls, v: list[ActionItem]) -> list[ActionItem]:
        return v[:10]

    @field_validator("deadlines")
    @classmethod
    def _limit_deadlines(cls, v: list[Deadline]) -> list[Deadline]:
        return v[:10]

    @field_validator("reply_draft")
    @classmethod
    def _reply(cls, v: str) -> str:
        return _clip(v, 4000)


class DocumentEntities(BaseModel):
    people: list[str] = Field(default_factory=list)
    organizations: list[str] = Field(default_factory=list)
    amounts: list[str] = Field(default_factory=list)
    dates: list[str] = Field(default_factory=list)
    emails: list[str] = Field(default_factory=list)

    @field_validator("people", "organizations", "amounts", "dates", "emails")
    @classmethod
    def _dedupe(cls, v: list[str]) -> list[str]:
        seen, result = set(), []
        for item in v:
            item = _clip(str(item), 120)
            if item and item.lower() not in seen:
                seen.add(item.lower())
                result.append(item)
        return result[:20]


class DocumentAnalysis(BaseModel):
    document_type: DocumentTypeLiteral
    summary: str
    key_points: list[str] = Field(default_factory=list)
    entities: DocumentEntities = Field(default_factory=DocumentEntities)
    deadlines: list[Deadline] = Field(default_factory=list)
    action_items: list[ActionItem] = Field(default_factory=list)
    suggested_department: Optional[str] = None

    @field_validator("summary")
    @classmethod
    def _summary(cls, v: str) -> str:
        return _clip(v, 2000)

    @field_validator("key_points")
    @classmethod
    def _points(cls, v: list[str]) -> list[str]:
        return [_clip(p, 300) for p in v if p and p.strip()][:8]

    @field_validator("action_items")
    @classmethod
    def _limit_actions(cls, v: list[ActionItem]) -> list[ActionItem]:
        return v[:15]

    @field_validator("deadlines")
    @classmethod
    def _limit_deadlines(cls, v: list[Deadline]) -> list[Deadline]:
        return v[:15]


class ReportNarrative(BaseModel):
    headline: str
    summary: str
    highlights: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)

    @field_validator("headline")
    @classmethod
    def _headline(cls, v: str) -> str:
        return _clip(v, 200)

    @field_validator("summary")
    @classmethod
    def _summary(cls, v: str) -> str:
        return _clip(v, 2000)

    @field_validator("highlights", "risks", "recommendations")
    @classmethod
    def _items(cls, v: list[str]) -> list[str]:
        return [_clip(i, 300) for i in v if i and i.strip()][:8]


AgentStepLiteral = Literal["email", "document", "task", "priority", "workflow", "reporting", "monitoring"]


class OrchestrationPlan(BaseModel):
    steps: list[AgentStepLiteral]
    reasoning: str = ""

    @field_validator("steps")
    @classmethod
    def _unique(cls, v: list[str]) -> list[str]:
        result: list[str] = []
        for step in v:
            if step in AGENT_KEYS and step != "manager":
                result.append(step)
        return result[:12]

    @field_validator("reasoning")
    @classmethod
    def _reasoning(cls, v: str) -> str:
        return _clip(v, 800)


class ConnectionTest(BaseModel):
    status: Literal["ok"]
    message: str
