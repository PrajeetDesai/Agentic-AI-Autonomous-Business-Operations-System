"""Executive Dashboard endpoint: KPIs, chart series, activity feed, deadlines and alerts in one call."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.constants import OPEN_TASK_STATUSES, PRIORITY_LEVELS, TASK_STATUSES
from app.core.deps import get_current_user, get_db
from app.database.models import Agent, Approval, Department, Document, Email, ExecutionLog, Task, User, Workflow
from app.database.session import utcnow
from app.schemas.serializers import log_out, task_out
from app.services import report_service, settings_service
from app.workflows import engine

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


def _trend_for_tasks(tasks: list[Task], days: int = 14) -> dict[str, list]:
    end = utcnow()
    start_day = (end - timedelta(days=days - 1)).date()
    labels = [start_day + timedelta(days=i) for i in range(days)]
    created = Counter(t.created_at.date() for t in tasks if t.created_at and t.created_at.date() >= start_day)
    completed = Counter(t.completed_at.date() for t in tasks if t.completed_at and t.completed_at.date() >= start_day)
    return {"labels": [d.strftime("%b %d") for d in labels], "created": [created[d] for d in labels],
            "completed": [completed[d] for d in labels]}


def _task_kpis(tasks: list[Task], now: datetime) -> dict[str, Any]:
    week_ago = now - timedelta(days=7)
    open_tasks = [t for t in tasks if t.status in OPEN_TASK_STATUSES]
    return {
        "open_tasks": len(open_tasks),
        "overdue_tasks": sum(1 for t in open_tasks if t.due_date and t.due_date < now),
        "critical_tasks": sum(1 for t in open_tasks if t.priority == "critical"),
        "due_this_week": sum(1 for t in open_tasks if t.due_date and now <= t.due_date <= now + timedelta(days=7)),
        "completed_7d": sum(1 for t in tasks if t.completed_at and t.completed_at >= week_ago),
        "created_7d": sum(1 for t in tasks if t.created_at >= week_ago),
        "unassigned_tasks": sum(1 for t in open_tasks if t.assignee_id is None),
        "escalated_tasks": sum(1 for t in open_tasks if t.escalated),
    }


def _task_charts(tasks: list[Task]) -> dict[str, Any]:
    open_tasks = [t for t in tasks if t.status in OPEN_TASK_STATUSES]
    by_status = Counter(t.status for t in tasks)
    by_priority = Counter(t.priority for t in open_tasks)
    return {
        "tasks_by_status": {"labels": list(TASK_STATUSES), "values": [by_status[s] for s in TASK_STATUSES]},
        "tasks_by_priority": {"labels": list(PRIORITY_LEVELS), "values": [by_priority[p] for p in PRIORITY_LEVELS]},
    }


def _upcoming(tasks: list[Task], now: datetime, limit: int = 8) -> list[dict]:
    upcoming = sorted((t for t in tasks if t.status in OPEN_TASK_STATUSES and t.due_date and t.due_date >= now - timedelta(days=30)),
                      key=lambda t: t.due_date or now)
    return [task_out(t) for t in upcoming[:limit]]


@router.get("/summary")
def summary(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    now = utcnow()
    monitoring = settings_service.get_internal(db, "monitoring.last_result") or {}

    if user.role == "employee":
        tasks = list(db.scalars(select(Task).where(or_(Task.assignee_id == user.id, Task.created_by_id == user.id))))
        logs = db.scalars(select(ExecutionLog).where(ExecutionLog.user_id == user.id)
                          .order_by(ExecutionLog.created_at.desc()).limit(10))
        pending_requests = len(list(db.scalars(select(Approval.id).where(Approval.requested_by_user_id == user.id,
                                                                        Approval.status == "pending"))))
        return {
            "scope": "personal",
            "generated_at": now.isoformat() + "Z",
            "kpis": {**_task_kpis(tasks, now), "my_pending_requests": pending_requests},
            "charts": {**_task_charts(tasks), "trend": _trend_for_tasks(tasks)},
            "recent_activity": [log_out(log) for log in logs],
            "upcoming_deadlines": _upcoming(tasks, now),
            "alerts": [],
            "health_score": None,
        }

    tasks = list(db.scalars(select(Task)))
    day_ago = now - timedelta(days=1)
    emails = list(db.scalars(select(Email).where(Email.status != "archived")))
    agents = list(db.scalars(select(Agent).order_by(Agent.id)))
    departments = list(db.scalars(select(Department).order_by(Department.name)))
    open_tasks = [t for t in tasks if t.status in OPEN_TASK_STATUSES]
    by_category = Counter(e.category for e in emails if e.category)
    dept_open = Counter(t.department_id for t in open_tasks)
    dept_overdue = Counter(t.department_id for t in open_tasks if t.due_date and t.due_date < now)
    kpis = {
        **_task_kpis(tasks, now),
        "emails_new": sum(1 for e in emails if e.status == "new"),
        "emails_24h": sum(1 for e in emails if e.received_at >= day_ago),
        "urgent_emails": sum(1 for e in emails if e.is_urgent and e.status not in ("replied",)),
        "documents_processed": len(list(db.scalars(select(Document.id).where(Document.status == "processed")))),
        "pending_approvals": len(list(db.scalars(select(Approval.id).where(Approval.status == "pending")))),
        "active_workflows": len(list(db.scalars(select(Workflow.id).where(Workflow.is_active.is_(True))))),
        "active_runs": engine.active_run_count(db),
        "agents_active": sum(1 for a in agents if a.enabled and a.status != "error"),
        "agents_total": len(agents),
        "agents_in_error": sum(1 for a in agents if a.status == "error"),
        "health_score": monitoring.get("health_score"),
    }
    charts = {
        **_task_charts(tasks),
        "trend": report_service.daily_trend(db, 14, now),
        "emails_by_category": {"labels": [c for c, _ in by_category.most_common()],
                               "values": [n for _, n in by_category.most_common()]},
        "department_workload": {"labels": [d.name for d in departments],
                                "open": [dept_open[d.id] for d in departments],
                                "overdue": [dept_overdue[d.id] for d in departments]},
        "agent_runs": {"labels": [a.name.replace(" Agent", "") for a in agents],
                       "successful": [a.successful_runs or 0 for a in agents],
                       "failed": [a.failed_runs or 0 for a in agents]},
    }
    logs = db.scalars(select(ExecutionLog).order_by(ExecutionLog.created_at.desc(), ExecutionLog.id.desc()).limit(12))
    return {
        "scope": "organization",
        "generated_at": now.isoformat() + "Z",
        "kpis": kpis,
        "charts": charts,
        "recent_activity": [log_out(log) for log in logs],
        "upcoming_deadlines": _upcoming(tasks, now),
        "alerts": monitoring.get("alerts", []),
        "health_score": monitoring.get("health_score"),
        "monitoring_checked_at": monitoring.get("checked_at"),
    }
