"""Task Agent: converts email/document requests into tasks, detects duplicates and assigns work."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents.base import AgentContext, BaseAgent
from app.core.constants import OPEN_TASK_STATUSES
from app.database.models import Document, Email, Task
from app.services import task_service

ACTOR = "Task Agent"


def _due(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.strptime(value[:10], "%Y-%m-%d").replace(hour=17)
    except ValueError:
        return None


class TaskAgent(BaseAgent):
    key = "task"
    name = "Task Agent"
    description = "Creates tasks from emails, documents and requests, prevents duplicates and assigns work to " \
                  "departments and employees based on workload."
    capabilities = ("task_creation", "duplicate_detection", "auto_assignment")

    def assigned_work(self, db: Session) -> dict[str, Any]:
        pending_emails = db.scalar(select(func.count(Email.id)).where(
            Email.status == "processed", Email.requires_action.is_(True), Email.tasks_generated.is_(False))) or 0
        pending_docs = db.scalar(select(func.count(Document.id)).where(
            Document.status == "processed", Document.tasks_generated.is_(False))) or 0
        unassigned = db.scalar(select(func.count(Task.id)).where(
            Task.status.in_(OPEN_TASK_STATUSES), Task.assignee_id.is_(None))) or 0
        queue = pending_emails + pending_docs + unassigned
        return {"queue": queue, "label": f"{pending_emails + pending_docs} source(s) to convert, "
                                         f"{unassigned} unassigned task(s)"}

    # ------------------------------------------------------------------ creation helpers
    def _create_items(self, db: Session, items: list[dict], *, source: str, source_id: int,
                      department_id: Optional[int], context: str, tags: list[str]) -> tuple[list[Task], list[dict]]:
        created, duplicates = [], []
        for item in items:
            title = (item.get("title") or "").strip()
            if len(title) < 3:
                continue
            description = (item.get("description") or "").strip()
            description = f"{description}\n\n{context}".strip() if description else context
            task, dups = task_service.create_task(
                db, title=title, description=description, due_date=_due(item.get("due_date")),
                base_priority=item.get("priority") or "medium", department_id=department_id, source=source,
                source_id=source_id, created_by_agent=ACTOR, tags=tags,
            )
            if task is None:
                duplicates.append({"title": title, "duplicate_of": dups[0][0].id, "similarity": dups[0][1]})
            else:
                created.append(task)
        return created, duplicates

    def create_from_emails(self, db: Session, email_ids: Optional[list[int]] = None) -> tuple[list[Task], list[dict]]:
        stmt = select(Email).where(Email.status.in_(("processed", "replied")), Email.requires_action.is_(True))
        stmt = stmt.where(Email.id.in_(email_ids)) if email_ids else stmt.where(Email.tasks_generated.is_(False))
        created, duplicates = [], []
        for email in db.scalars(stmt):
            if email.tasks_generated and not email_ids:
                continue
            tags = [t for t in (email.category, "urgent" if email.is_urgent else None) if t]
            context = f"Source: email from {email.sender_name or email.sender_email} — \"{email.subject}\""
            new, dups = self._create_items(db, email.action_items or [], source="email", source_id=email.id,
                                           department_id=email.department_id, context=context, tags=tags)
            email.tasks_generated = True
            email.tasks_created = (email.tasks_created or 0) + len(new)
            created += new
            duplicates += dups
        return created, duplicates

    def create_from_documents(self, db: Session, document_ids: Optional[list[int]] = None,
                              action_indexes: Optional[list[int]] = None) -> tuple[list[Task], list[dict]]:
        stmt = select(Document).where(Document.status == "processed")
        stmt = stmt.where(Document.id.in_(document_ids)) if document_ids else stmt.where(Document.tasks_generated.is_(False))
        created, duplicates = [], []
        for doc in db.scalars(stmt):
            items = doc.action_items or []
            if action_indexes is not None:
                items = [items[i] for i in action_indexes if 0 <= i < len(items)]
            tags = [t for t in (doc.doc_type, "document") if t]
            context = f"Source: document \"{doc.original_name}\""
            new, dups = self._create_items(db, items, source="document", source_id=doc.id,
                                           department_id=doc.department_id, context=context, tags=tags)
            doc.tasks_generated = True
            doc.tasks_created = (doc.tasks_created or 0) + len(new)
            created += new
            duplicates += dups
        return created, duplicates

    def auto_assign(self, db: Session, task_ids: Optional[list[int]] = None) -> list[dict]:
        stmt = select(Task).where(Task.status.in_(OPEN_TASK_STATUSES), Task.assignee_id.is_(None))
        if task_ids:
            stmt = stmt.where(Task.id.in_(task_ids))
        assignments = []
        for task in db.scalars(stmt.order_by(Task.priority_score.desc())):
            result = task_service.auto_assign(db, task, ACTOR)
            if result:
                assignments.append(result)
            db.flush()
        return assignments

    # ------------------------------------------------------------------ entry point
    def execute(self, db: Session, payload: dict[str, Any], ctx: AgentContext) -> dict[str, Any]:
        action = payload.get("action", "create_from_pending")
        created: list[Task] = []
        duplicates: list[dict] = []
        assignments: list[dict] = []

        if action in ("create_from_emails", "create_from_pending"):
            new, dups = self.create_from_emails(db, payload.get("email_ids"))
            created += new
            duplicates += dups
        if action in ("create_from_documents", "create_from_pending"):
            new, dups = self.create_from_documents(db, payload.get("document_ids"), payload.get("action_indexes"))
            created += new
            duplicates += dups
        if action == "create":
            for spec in payload.get("tasks", []):
                task, dups = task_service.create_task(
                    db, title=spec["title"], description=spec.get("description", ""), due_date=_due(spec.get("due_date")),
                    base_priority=spec.get("priority", "medium"), department_id=spec.get("department_id"),
                    source=spec.get("source", "agent"), created_by_agent=ACTOR, tags=spec.get("tags"))
                if task is None:
                    duplicates.append({"title": spec["title"], "duplicate_of": dups[0][0].id, "similarity": dups[0][1]})
                else:
                    created.append(task)
        db.flush()
        if action == "auto_assign":
            assignments = self.auto_assign(db, payload.get("task_ids"))
        elif payload.get("auto_assign") and created:
            assignments = self.auto_assign(db, [t.id for t in created])
        if action not in ("create_from_emails", "create_from_documents", "create_from_pending", "create", "auto_assign"):
            raise ValueError(f"Unknown task agent action '{action}'")
        db.commit()

        parts = []
        if action != "auto_assign":
            parts.append(f"Created {len(created)} task(s)")
            if duplicates:
                parts.append(f"skipped {len(duplicates)} duplicate(s)")
        if assignments or action == "auto_assign":
            parts.append(f"assigned {len(assignments)} task(s)")
        return {"summary": ", ".join(parts).capitalize(), "created_task_ids": [t.id for t in created],
                "tasks_created": len(created), "duplicates_skipped": len(duplicates), "duplicates": duplicates,
                "assigned_count": len(assignments), "assignments": assignments,
                "unassigned_count": sum(1 for t in created if t.assignee_id is None)}
