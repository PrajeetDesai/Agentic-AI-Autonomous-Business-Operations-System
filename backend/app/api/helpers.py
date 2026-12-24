"""Shared helpers for API routers: agent invocation, pagination and lookups."""
from __future__ import annotations

from typing import Any, Optional, TypeVar

from fastapi import HTTPException, status
from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.agents.base import AgentContext, AgentDisabledError, AgentError
from app.agents.registry import get_agent
from app.database.models import User

T = TypeVar("T")


def run_agent(db: Session, key: str, payload: Optional[dict[str, Any]], user: Optional[User],
              triggered_by: str = "user") -> dict[str, Any]:
    """Run an agent on behalf of a user, translating agent failures into HTTP errors."""
    try:
        return get_agent(key).run(db, payload or {}, AgentContext(triggered_by=triggered_by,
                                                                 user_id=user.id if user else None))
    except AgentDisabledError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except AgentError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc


def paginate(db: Session, stmt: Select, page: int, page_size: int, order_by: Any) -> tuple[list[Any], int]:
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    rows = list(db.scalars(stmt.order_by(*order_by if isinstance(order_by, (list, tuple)) else (order_by,))
                           .offset((page - 1) * page_size).limit(page_size)))
    return rows, total


def get_or_404(db: Session, model: type[T], obj_id: int, label: str) -> T:
    obj = db.get(model, obj_id)
    if obj is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{label} not found")
    return obj


def split_csv(value: Optional[str]) -> list[str]:
    return [v.strip() for v in (value or "").split(",") if v.strip()]
