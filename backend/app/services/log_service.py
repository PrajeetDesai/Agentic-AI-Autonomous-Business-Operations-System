"""Execution / activity logging used by agents, workflows and user actions."""
from __future__ import annotations

import logging
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.database.models import ExecutionLog, User

logger = logging.getLogger("opspilot")


def log_event(
    db: Session,
    *,
    action: str,
    message: str,
    actor_type: str = "system",
    actor_name: str = "System",
    status: str = "success",
    level: str = "info",
    agent_key: Optional[str] = None,
    user_id: Optional[int] = None,
    workflow_run_id: Optional[int] = None,
    entity_type: Optional[str] = None,
    entity_id: Optional[int] = None,
    details: Optional[dict[str, Any]] = None,
    duration_ms: Optional[float] = None,
    commit: bool = False,
) -> ExecutionLog:
    entry = ExecutionLog(
        action=action,
        message=message[:4000],
        actor_type=actor_type,
        actor_name=actor_name,
        status=status,
        level=level,
        agent_key=agent_key,
        user_id=user_id,
        workflow_run_id=workflow_run_id,
        entity_type=entity_type,
        entity_id=entity_id,
        details=details or {},
        duration_ms=duration_ms,
    )
    db.add(entry)
    if commit:
        db.commit()
    log_fn = logger.error if level == "error" else logger.warning if level == "warning" else logger.info
    log_fn("[%s:%s] %s - %s", actor_type, actor_name, action, message)
    return entry


def log_user_action(db: Session, user: User, action: str, message: str, *, entity_type: str | None = None,
                    entity_id: int | None = None, details: dict[str, Any] | None = None,
                    status: str = "success", level: str = "info", commit: bool = False) -> ExecutionLog:
    return log_event(
        db, action=action, message=message, actor_type="user", actor_name=user.full_name,
        user_id=user.id, entity_type=entity_type, entity_id=entity_id, details=details,
        status=status, level=level, commit=commit,
    )
