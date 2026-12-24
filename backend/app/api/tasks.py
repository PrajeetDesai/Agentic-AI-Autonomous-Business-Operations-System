"""Task management endpoints: CRUD, Kanban board, duplicates, history, comments and assignment."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.api.helpers import run_agent
from app.core.constants import OPEN_TASK_STATUSES, TASK_STATUSES
from app.core.deps import get_current_user, get_db, require_permissions
from app.core.permissions import has_permission
from app.database.models import Department, Task, User
from app.database.session import utcnow
from app.schemas.requests import AssignRequest, CommentCreate, DuplicateCheck, TaskCreate, TaskUpdate
from app.schemas.serializers import task_history_out, task_out
from app.services import task_service
from app.services.log_service import log_user_action
from app.workflows import events

router = APIRouter(prefix="/tasks", tags=["tasks"])

SORT_COLUMNS = {
    "priority_score": Task.priority_score, "due_date": Task.due_date, "created_at": Task.created_at,
    "updated_at": Task.updated_at, "title": Task.title, "status": Task.status,
}


def _filtered(user: User, *, status_filter: Optional[str] = None, priority: Optional[str] = None,
              department_id: Optional[int] = None, assignee: Optional[str] = None, source: Optional[str] = None,
              overdue: Optional[bool] = None, escalated: Optional[bool] = None, search: Optional[str] = None):
    stmt = select(Task).options(selectinload(Task.assignee), selectinload(Task.department), selectinload(Task.creator))
    visibility = task_service.visible_tasks_filter(user)
    if visibility is not None:
        stmt = stmt.where(visibility)
    if status_filter:
        stmt = stmt.where(Task.status.in_([s.strip() for s in status_filter.split(",") if s.strip()]))
    if priority:
        stmt = stmt.where(Task.priority.in_([p.strip() for p in priority.split(",") if p.strip()]))
    if department_id:
        stmt = stmt.where(Task.department_id == department_id)
    if assignee == "me":
        stmt = stmt.where(Task.assignee_id == user.id)
    elif assignee == "unassigned":
        stmt = stmt.where(Task.assignee_id.is_(None))
    elif assignee and assignee.isdigit():
        stmt = stmt.where(Task.assignee_id == int(assignee))
    if source:
        stmt = stmt.where(Task.source == source)
    if overdue is True:
        stmt = stmt.where(Task.status.in_(OPEN_TASK_STATUSES), Task.due_date < utcnow())
    if escalated is True:
        stmt = stmt.where(Task.escalated.is_(True), Task.status.in_(OPEN_TASK_STATUSES))
    if search:
        like = f"%{search.strip().lower()}%"
        stmt = stmt.where(or_(func.lower(Task.title).like(like), func.lower(Task.description).like(like)))
    return stmt


def _get_task(db: Session, task_id: int, user: User) -> Task:
    task = db.get(Task, task_id)
    if task is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Task not found")
    if not task_service.can_view_task(user, task):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have access to this task")
    return task


@router.get("")
def list_tasks(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    priority: Optional[str] = None,
    department_id: Optional[int] = None,
    assignee: Optional[str] = Query(default=None, max_length=20),
    source: Optional[str] = None,
    overdue: Optional[bool] = None,
    escalated: Optional[bool] = None,
    search: Optional[str] = Query(default=None, max_length=100),
    sort: str = "priority_score",
    order: str = "desc",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    stmt = _filtered(user, status_filter=status_filter, priority=priority, department_id=department_id,
                     assignee=assignee, source=source, overdue=overdue, escalated=escalated, search=search)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    column = SORT_COLUMNS.get(sort, Task.priority_score)
    ordering = column.asc() if order == "asc" else column.desc()
    rows = db.scalars(stmt.order_by(ordering.nulls_last(), Task.id.desc()).offset((page - 1) * page_size).limit(page_size))
    return {"items": [task_out(t) for t in rows], "total": total, "page": page, "page_size": page_size}


@router.get("/board")
def kanban_board(
    priority: Optional[str] = None,
    department_id: Optional[int] = None,
    assignee: Optional[str] = Query(default=None, max_length=20),
    search: Optional[str] = Query(default=None, max_length=100),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    columns = {}
    for column in ("todo", "in_progress", "review", "done"):
        stmt = _filtered(user, status_filter=column, priority=priority, department_id=department_id,
                         assignee=assignee, search=search)
        order = Task.completed_at.desc() if column == "done" else Task.priority_score.desc()
        limit = 40 if column == "done" else 200
        columns[column] = [task_out(t) for t in db.scalars(stmt.order_by(order).limit(limit))]
    return {"columns": columns}


@router.get("/stats")
def task_stats(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    base = _filtered(user)
    tasks = list(db.scalars(base))
    now = utcnow()
    open_tasks = [t for t in tasks if t.status in OPEN_TASK_STATUSES]
    return {
        "total": len(tasks),
        "open": len(open_tasks),
        "overdue": sum(1 for t in open_tasks if t.due_date and t.due_date < now),
        "unassigned": sum(1 for t in open_tasks if t.assignee_id is None),
        "escalated": sum(1 for t in open_tasks if t.escalated),
        "mine": sum(1 for t in open_tasks if t.assignee_id == user.id),
        "by_status": {s: sum(1 for t in tasks if t.status == s) for s in TASK_STATUSES},
        "by_priority": {p: sum(1 for t in open_tasks if t.priority == p) for p in ("critical", "high", "medium", "low")},
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_task(payload: TaskCreate, user: User = Depends(require_permissions("tasks:create")),
                db: Session = Depends(get_db)) -> dict:
    if payload.assignee_id and payload.assignee_id != user.id and not has_permission(user.role, "tasks:assign"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You can only assign tasks to yourself")
    if payload.department_id and db.get(Department, payload.department_id) is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Department not found")
    department_id = payload.department_id or (user.department_id if user.role == "employee" else None)
    try:
        task, duplicates = task_service.create_task(
            db, title=payload.title, description=payload.description or "", due_date=payload.due_date,
            base_priority=payload.base_priority, assignee_id=payload.assignee_id, department_id=department_id,
            source="manual", created_by=user, tags=payload.tags, estimated_hours=payload.estimated_hours,
            check_duplicates=not payload.force)
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    if task is None:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, detail={
            "message": "Possible duplicate task found. Submit again with force=true to create it anyway.",
            "duplicates": [{"id": t.id, "title": t.title, "status": t.status, "similarity": score}
                           for t, score in duplicates]})
    log_user_action(db, user, "task.created", f"Created task \"{task.title}\"", entity_type="task", entity_id=task.id)
    db.commit()
    events.emit(db, "task.created", {"task_ids": [task.id], "task_count": 1,
                                     "unassigned_count": 0 if task.assignee_id else 1, "source": "manual"},
                user_id=user.id)
    db.refresh(task)
    return task_out(task)


@router.post("/check-duplicates")
def check_duplicates(payload: DuplicateCheck, _: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    matches = task_service.find_duplicates(db, payload.title, payload.description or "", payload.exclude_id)
    return {"duplicates": [{"id": t.id, "title": t.title, "status": t.status, "similarity": s} for t, s in matches]}


@router.get("/duplicates")
def scan_duplicates(_: User = Depends(require_permissions("tasks:read_all")), db: Session = Depends(get_db)) -> dict:
    return {"pairs": task_service.scan_duplicates(db)}


@router.post("/recalculate-priorities")
def recalculate(user: User = Depends(require_permissions("tasks:update_all")), db: Session = Depends(get_db)) -> dict:
    result = run_agent(db, "priority", {}, user)
    return {"summary": result["summary"], "scored": result["scored"], "overdue_count": result["overdue_count"]}


@router.get("/{task_id}")
def get_task(task_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    task = _get_task(db, task_id, user)
    data = task_out(task)
    data["history"] = [task_history_out(h) for h in reversed(task.history)]
    data["source_label"] = task_service.source_label(db, task)
    return data


@router.patch("/{task_id}")
def update_task(task_id: int, payload: TaskUpdate, user: User = Depends(get_current_user),
                db: Session = Depends(get_db)) -> dict:
    task = _get_task(db, task_id, user)
    can_all = has_permission(user.role, "tasks:update_all")
    if not can_all and not (has_permission(user.role, "tasks:update_own") and task_service.can_edit_task(user, task)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You cannot edit this task")
    changes = payload.model_dump(exclude_unset=True)
    if ("assignee_id" in changes or "department_id" in changes) and not has_permission(user.role, "tasks:assign"):
        if changes.get("assignee_id") not in (None, user.id) or "department_id" in changes:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have permission to reassign tasks")
    try:
        changed = task_service.update_task(db, task, changes, user)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    if changed:
        log_user_action(db, user, "task.updated", f"Updated task \"{task.title}\" ({', '.join(changed)})",
                        entity_type="task", entity_id=task.id)
    db.commit()
    db.refresh(task)
    return task_out(task)


@router.delete("/{task_id}")
def delete_task(task_id: int, user: User = Depends(require_permissions("tasks:delete")),
                db: Session = Depends(get_db)) -> dict:
    task = _get_task(db, task_id, user)
    title = task.title
    db.delete(task)
    log_user_action(db, user, "task.deleted", f"Deleted task \"{title}\"", entity_type="task", entity_id=task_id)
    db.commit()
    return {"message": f"Task \"{title}\" deleted"}


@router.get("/{task_id}/history")
def task_history(task_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> list[dict]:
    task = _get_task(db, task_id, user)
    return [task_history_out(h) for h in reversed(task.history)]


@router.post("/{task_id}/comments", status_code=status.HTTP_201_CREATED)
def add_comment(task_id: int, payload: CommentCreate, user: User = Depends(get_current_user),
                db: Session = Depends(get_db)) -> dict:
    task = _get_task(db, task_id, user)
    entry = task_service.add_comment(db, task, user, payload.text)
    db.commit()
    return task_history_out(entry)


@router.post("/{task_id}/assign")
def assign(task_id: int, payload: AssignRequest, user: User = Depends(require_permissions("tasks:assign")),
           db: Session = Depends(get_db)) -> dict:
    task = _get_task(db, task_id, user)
    if payload.auto:
        result = task_service.auto_assign(db, task, actor=f"{user.full_name} (auto-assign)")
        if result is None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "No suitable department or assignee was found")
    else:
        assignee = db.get(User, payload.assignee_id) if payload.assignee_id else None
        if payload.assignee_id and (assignee is None or not assignee.is_active):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Assignee not found or inactive")
        department = db.get(Department, payload.department_id) if payload.department_id else None
        if payload.department_id and department is None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Department not found")
        task_service.assign_task(db, task, assignee, department, user.full_name, user_id=user.id)
    task_service.apply_priority(db, task, user.full_name)
    log_user_action(db, user, "task.assigned", f"Assigned task \"{task.title}\"", entity_type="task", entity_id=task.id)
    db.commit()
    db.refresh(task)
    return task_out(task)
