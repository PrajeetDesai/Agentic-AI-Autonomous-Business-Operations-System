"""Priority Agent: scores open tasks 0-100 and identifies urgent and overdue work."""
from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents.base import AgentContext, BaseAgent
from app.core.constants import OPEN_TASK_STATUSES
from app.database.models import Task
from app.database.session import utcnow
from app.services import task_service


class PriorityAgent(BaseAgent):
    key = "priority"
    name = "Priority Agent"
    description = "Calculates a 0-100 priority score for every open task from deadlines, urgency signals, " \
                  "escalations and age, and flags urgent and overdue work."
    capabilities = ("priority_scoring", "overdue_detection", "urgency_ranking")

    def assigned_work(self, db: Session) -> dict[str, Any]:
        open_tasks = db.scalar(select(func.count(Task.id)).where(Task.status.in_(OPEN_TASK_STATUSES))) or 0
        overdue = db.scalar(select(func.count(Task.id)).where(Task.status.in_(OPEN_TASK_STATUSES),
                                                              Task.due_date < utcnow())) or 0
        return {"queue": open_tasks, "label": f"{open_tasks} open task(s) monitored, {overdue} overdue"}

    def execute(self, db: Session, payload: dict[str, Any], ctx: AgentContext) -> dict[str, Any]:
        stmt = select(Task).where(Task.status.in_(OPEN_TASK_STATUSES))
        if payload.get("task_ids"):
            stmt = stmt.where(Task.id.in_(payload["task_ids"]))
        now = utcnow()
        tasks = list(db.scalars(stmt))
        newly_overdue = task_service.refresh_overdue(db, now)
        changed = 0
        for task in tasks:
            if task_service.apply_priority(db, task, self.name, now):
                changed += 1
        for task in newly_overdue:
            task_service.record_history(db, task, self.name, "overdue_detected", note="Deadline passed; task is overdue")
        db.commit()
        overdue = [t for t in tasks if t.is_overdue]
        urgent = sorted([t for t in tasks if t.priority in ("critical", "high")], key=lambda t: -t.priority_score)
        top = [{"id": t.id, "title": t.title, "score": t.priority_score, "priority": t.priority,
                "is_overdue": t.is_overdue} for t in sorted(tasks, key=lambda t: -t.priority_score)[:5]]
        summary = (f"Scored {len(tasks)} open task(s): {len(urgent)} high/critical, {len(overdue)} overdue"
                   f"{f', {len(newly_overdue)} newly overdue' if newly_overdue else ''}, {changed} priority change(s)")
        return {"summary": summary, "scored": len(tasks), "urgent_count": len(urgent), "overdue_count": len(overdue),
                "newly_overdue": len(newly_overdue), "priority_changes": changed, "top_tasks": top,
                "overdue_task_ids": [t.id for t in overdue]}
