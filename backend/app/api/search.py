"""Global search across tasks, emails, documents, workflows and users (respecting role visibility)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db
from app.core.permissions import has_permission
from app.database.models import Document, Email, Task, User, Workflow
from app.schemas.common import iso
from app.services.task_service import visible_tasks_filter

router = APIRouter(tags=["search"])
LIMIT = 6


@router.get("/search")
def search(q: str = Query(min_length=2, max_length=100), user: User = Depends(get_current_user),
           db: Session = Depends(get_db)) -> dict:
    like = f"%{q.strip().lower()}%"
    results: dict[str, list[dict]] = {}

    task_stmt = select(Task).where(or_(func.lower(Task.title).like(like), func.lower(Task.description).like(like)))
    visibility = visible_tasks_filter(user)
    if visibility is not None:
        task_stmt = task_stmt.where(visibility)
    results["tasks"] = [{"id": t.id, "title": t.title, "subtitle": f"{t.status.replace('_', ' ')} · {t.priority}",
                         "link": f"#/tasks?task={t.id}"}
                        for t in db.scalars(task_stmt.order_by(Task.priority_score.desc()).limit(LIMIT))]

    if has_permission(user.role, "emails:read"):
        email_stmt = select(Email).where(or_(func.lower(Email.subject).like(like), func.lower(Email.sender_email).like(like),
                                             func.lower(Email.sender_name).like(like)))
        if user.role == "employee":
            email_stmt = email_stmt.where(Email.department_id == user.department_id)
        results["emails"] = [{"id": e.id, "title": e.subject, "subtitle": f"{e.sender_name or e.sender_email} · "
                                                                           f"{iso(e.received_at)[:10]}",
                              "link": f"#/emails?email={e.id}"}
                             for e in db.scalars(email_stmt.order_by(Email.received_at.desc()).limit(LIMIT))]

    if has_permission(user.role, "documents:read"):
        doc_stmt = select(Document).where(or_(func.lower(Document.original_name).like(like),
                                              func.lower(Document.summary).like(like)))
        if user.role == "employee":
            doc_stmt = doc_stmt.where(or_(Document.uploaded_by_id == user.id,
                                          Document.department_id == user.department_id))
        results["documents"] = [{"id": d.id, "title": d.original_name,
                                 "subtitle": f"{d.file_type.upper()} · {d.doc_type or d.status}",
                                 "link": f"#/documents?document={d.id}"}
                                for d in db.scalars(doc_stmt.order_by(Document.created_at.desc()).limit(LIMIT))]

    if has_permission(user.role, "workflows:read"):
        wf_stmt = select(Workflow).where(or_(func.lower(Workflow.name).like(like),
                                             func.lower(Workflow.description).like(like)))
        results["workflows"] = [{"id": w.id, "title": w.name, "subtitle": f"{w.trigger_type} trigger",
                                 "link": f"#/workflows?workflow={w.id}"} for w in db.scalars(wf_stmt.limit(LIMIT))]

    if has_permission(user.role, "users:read"):
        user_stmt = select(User).where(or_(func.lower(User.full_name).like(like), func.lower(User.email).like(like)))
        results["users"] = [{"id": u.id, "title": u.full_name, "subtitle": f"{u.role} · {u.email}",
                             "link": "#/settings?tab=users"} for u in db.scalars(user_stmt.limit(LIMIT))]

    return {"query": q, "results": results, "total": sum(len(v) for v in results.values())}
