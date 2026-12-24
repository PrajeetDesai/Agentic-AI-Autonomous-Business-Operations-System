"""Task business logic: creation, priority scoring, duplicates, assignment, history and escalation."""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from difflib import SequenceMatcher
from typing import Any, Optional

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.constants import DEPARTMENT_KEYWORDS, OPEN_TASK_STATUSES, PRIORITY_WEIGHTS, priority_level_from_score
from app.database.models import Department, Document, Email, Task, TaskHistory, User
from app.database.session import utcnow
from app.services import settings_service
from app.services.notification_service import notify_roles, notify_user

BASE_PRIORITY_POINTS = {"low": 10, "medium": 25, "high": 40, "critical": 55}
URGENT_KEYWORDS = ("urgent", "asap", "critical", "immediately", "escalat", "blocker", "outage", "emergency",
                   "legal", "compliance", "security", "overdue", "penalty")
STOPWORDS = {"the", "a", "an", "to", "for", "of", "and", "or", "on", "in", "by", "with", "at", "from", "please",
             "our", "your", "this", "that", "is", "be", "it", "as", "we", "you", "i"}


# --------------------------------------------------------------------------- priority scoring
def compute_priority(db: Session, task: Task, now: Optional[datetime] = None) -> tuple[int, str, list[dict[str, Any]]]:
    """Return (score 0-100, level, factor breakdown)."""
    now = now or utcnow()
    factors: list[dict[str, Any]] = []

    def add(label: str, points: int) -> None:
        if points:
            factors.append({"label": label, "points": points})

    add(f"Base priority ({task.base_priority})", BASE_PRIORITY_POINTS.get(task.base_priority, 25))

    if task.due_date:
        hours_left = (task.due_date - now).total_seconds() / 3600
        if hours_left < 0 and task.status in OPEN_TASK_STATUSES:
            days_overdue = abs(hours_left) / 24
            add("Deadline passed", 30)
            add(f"Overdue by {days_overdue:.1f} days", 10 + min(10, int(days_overdue * 2)))
        elif hours_left <= 24:
            add("Due within 24 hours", 25)
        elif hours_left <= 72:
            add("Due within 3 days", 18)
        elif hours_left <= 168:
            add("Due within 7 days", 10)
        else:
            add("Deadline set", 4)

    text = f"{task.title} {task.description or ''}".lower()
    hits = [kw for kw in URGENT_KEYWORDS if kw in text]
    if hits:
        add(f"Urgency keywords ({', '.join(hits[:3])})", min(15, 8 + 3 * (len(hits) - 1)))

    if task.source == "email" and task.source_id:
        email = db.get(Email, task.source_id)
        if email is not None and email.is_urgent:
            add("Originated from an urgent email", 8)
    elif task.source == "document":
        add("Document-driven request", 3)

    if task.escalated:
        add(f"Escalated (level {task.escalation_level})", min(10, 5 * max(1, task.escalation_level)))

    created = task.created_at or now
    age_days = max(0, (now - created).days)
    add("Open for a while", min(5, age_days // 3))

    if task.status == "review":
        add("In review (near completion)", -5)
    if task.status in ("done", "cancelled"):
        add("Closed task", -40)

    score = max(0, min(100, sum(f["points"] for f in factors)))
    return score, priority_level_from_score(score), factors


def apply_priority(db: Session, task: Task, actor: str = "Priority Agent", now: Optional[datetime] = None) -> bool:
    """Recompute and store priority. Returns True when the priority level changed."""
    score, level, factors = compute_priority(db, task, now)
    old_level = task.priority
    task.priority_score = score
    task.priority_factors = factors
    task.is_overdue = bool(task.due_date and task.status in OPEN_TASK_STATUSES and task.due_date < (now or utcnow()))
    if old_level != level:
        task.priority = level
        if task.id:
            record_history(db, task, actor, "priority_changed", "priority", old_level, level,
                           note=f"Priority score recalculated to {score}")
        return True
    return False


# --------------------------------------------------------------------------- duplicates
def normalize_title(text: str) -> str:
    words = re.findall(r"[a-z0-9]+", (text or "").lower())
    return " ".join(w for w in words if w not in STOPWORDS)


def similarity(a: str, b: str) -> float:
    na, nb = normalize_title(a), normalize_title(b)
    if not na or not nb:
        return 0.0
    ratio = SequenceMatcher(None, na, nb).ratio()
    sa, sb = set(na.split()), set(nb.split())
    jaccard = len(sa & sb) / len(sa | sb) if sa | sb else 0.0
    return round(max(ratio, jaccard), 3)


def find_duplicates(db: Session, title: str, description: str = "", exclude_id: Optional[int] = None,
                    threshold: Optional[float] = None, limit: int = 5) -> list[tuple[Task, float]]:
    threshold = float(threshold if threshold is not None else settings_service.get_setting(db, "tasks.duplicate_threshold"))
    stmt = select(Task).where(Task.status.in_(OPEN_TASK_STATUSES))
    if exclude_id:
        stmt = stmt.where(Task.id != exclude_id)
    results = []
    for task in db.scalars(stmt):
        score = similarity(title, task.title)
        if description and task.description and score >= threshold - 0.1:
            score = max(score, round((score * 0.7) + similarity(description, task.description) * 0.3, 3))
        if score >= threshold:
            results.append((task, score))
    results.sort(key=lambda r: -r[1])
    return results[:limit]


def scan_duplicates(db: Session, threshold: Optional[float] = None) -> list[dict[str, Any]]:
    threshold = float(threshold if threshold is not None else settings_service.get_setting(db, "tasks.duplicate_threshold"))
    tasks = list(db.scalars(select(Task).where(Task.status.in_(OPEN_TASK_STATUSES)).order_by(Task.id)))
    pairs = []
    for i, first in enumerate(tasks):
        for second in tasks[i + 1:]:
            score = similarity(first.title, second.title)
            if score >= threshold:
                pairs.append({"task_a": {"id": first.id, "title": first.title, "status": first.status},
                              "task_b": {"id": second.id, "title": second.title, "status": second.status},
                              "similarity": score})
    pairs.sort(key=lambda p: -p["similarity"])
    return pairs[:100]


# --------------------------------------------------------------------------- history
def record_history(db: Session, task: Task, actor: str, action: str, field: Optional[str] = None,
                   old: Any = None, new: Any = None, note: Optional[str] = None,
                   user_id: Optional[int] = None) -> TaskHistory:
    entry = TaskHistory(task_id=task.id, user_id=user_id, actor=actor, action=action, field=field,
                        old_value=None if old is None else str(old), new_value=None if new is None else str(new),
                        note=note)
    db.add(entry)
    return entry


# --------------------------------------------------------------------------- assignment
def infer_department(db: Session, text: str) -> Optional[Department]:
    lower = (text or "").lower()
    scores = {name: sum(1 for kw in kws if kw in lower) for name, kws in DEPARTMENT_KEYWORDS.items()}
    best = max(scores, key=lambda n: scores[n])
    name = best if scores[best] > 0 else "Operations"
    return db.scalar(select(Department).where(func.lower(Department.name) == name.lower()))


def department_by_name(db: Session, name: Optional[str]) -> Optional[Department]:
    if not name:
        return None
    return db.scalar(select(Department).where(func.lower(Department.name) == name.strip().lower()))


def workload(db: Session, user_id: int) -> float:
    rows = db.execute(select(Task.priority, func.count(Task.id))
                      .where(Task.assignee_id == user_id, Task.status.in_(OPEN_TASK_STATUSES))
                      .group_by(Task.priority)).all()
    return sum(PRIORITY_WEIGHTS.get(priority, 1.0) * count for priority, count in rows)


def pick_assignee(db: Session, department_id: Optional[int]) -> Optional[User]:
    if department_id is None:
        return None
    members = list(db.scalars(select(User).where(User.department_id == department_id, User.is_active.is_(True),
                                                 User.role.in_(("employee", "manager")))))
    if not members:
        return None
    employees = [m for m in members if m.role == "employee"] or members
    return min(employees, key=lambda u: (workload(db, u.id), u.id))


def assign_task(db: Session, task: Task, assignee: Optional[User], department: Optional[Department],
                actor: str, user_id: Optional[int] = None, reason: str = "") -> None:
    if department is not None and task.department_id != department.id:
        old = task.department.name if task.department else None
        task.department_id = department.id
        task.department = department
        record_history(db, task, actor, "department_changed", "department", old, department.name, user_id=user_id)
    if assignee is not None and task.assignee_id != assignee.id:
        old = task.assignee.full_name if task.assignee else None
        task.assignee_id = assignee.id
        task.assignee = assignee
        record_history(db, task, actor, "assigned", "assignee", old, assignee.full_name, note=reason or None,
                       user_id=user_id)
        if assignee.id != user_id:
            notify_user(db, assignee.id, "New task assigned to you",
                        f"\"{task.title}\" was assigned to you by {actor}.", type="info", category="task",
                        link=f"#/tasks?task={task.id}")


def auto_assign(db: Session, task: Task, actor: str = "Task Agent") -> Optional[dict[str, Any]]:
    department = task.department or infer_department(db, f"{task.title} {task.description or ''}")
    assignee = pick_assignee(db, department.id if department else None)
    if department is None and assignee is None:
        return None
    reason = f"Lowest workload in {department.name}" if department and assignee else "Department routing"
    assign_task(db, task, assignee, department, actor, reason=reason)
    return {"task_id": task.id, "title": task.title, "department": department.name if department else None,
            "assignee": assignee.full_name if assignee else None, "reason": reason}


# --------------------------------------------------------------------------- create / update
def create_task(
    db: Session,
    *,
    title: str,
    description: str = "",
    due_date: Optional[datetime] = None,
    base_priority: str = "medium",
    assignee_id: Optional[int] = None,
    department_id: Optional[int] = None,
    source: str = "manual",
    source_id: Optional[int] = None,
    created_by: Optional[User] = None,
    created_by_agent: Optional[str] = None,
    tags: Optional[list[str]] = None,
    estimated_hours: Optional[float] = None,
    check_duplicates: bool = True,
) -> tuple[Optional[Task], list[tuple[Task, float]]]:
    title = re.sub(r"\s+", " ", title or "").strip()
    if len(title) < 3:
        raise ValueError("Task title must be at least 3 characters")
    if check_duplicates:
        duplicates = find_duplicates(db, title, description)
        if duplicates:
            return None, duplicates
    actor = created_by.full_name if created_by else (created_by_agent or "System")
    task = Task(
        title=title[:255], description=description or "", due_date=due_date, base_priority=base_priority,
        department_id=department_id, source=source, source_id=source_id,
        created_by_id=created_by.id if created_by else None, created_by_agent=created_by_agent,
        tags=tags or [], estimated_hours=estimated_hours, created_at=utcnow(),
    )
    db.add(task)
    db.flush()
    record_history(db, task, actor, "created", note=f"Task created from {source}",
                   user_id=created_by.id if created_by else None)
    if assignee_id:
        assignee = db.get(User, assignee_id)
        if assignee is None or not assignee.is_active:
            raise ValueError("Assignee not found or inactive")
        assign_task(db, task, assignee, None, actor, user_id=created_by.id if created_by else None)
    apply_priority(db, task, actor)
    return task, []


TRACKED_FIELDS = ("title", "description", "status", "base_priority", "due_date", "department_id", "assignee_id",
                  "tags", "estimated_hours")


def update_task(db: Session, task: Task, changes: dict[str, Any], actor: User) -> list[str]:
    changed: list[str] = []
    now = utcnow()
    for field in TRACKED_FIELDS:
        if field not in changes:
            continue
        new = changes[field]
        old = getattr(task, field)
        if new == old:
            continue
        if field == "assignee_id":
            assignee = db.get(User, new) if new else None
            if new and (assignee is None or not assignee.is_active):
                raise ValueError("Assignee not found or inactive")
            if assignee is None:
                record_history(db, task, actor.full_name, "unassigned", "assignee",
                               task.assignee.full_name if task.assignee else None, None, user_id=actor.id)
                task.assignee_id = None
                task.assignee = None
            else:
                assign_task(db, task, assignee, None, actor.full_name, user_id=actor.id)
            changed.append(field)
            continue
        if field == "department_id":
            department = db.get(Department, new) if new else None
            if new and department is None:
                raise ValueError("Department not found")
            record_history(db, task, actor.full_name, "department_changed", "department",
                           task.department.name if task.department else None,
                           department.name if department else None, user_id=actor.id)
            task.department_id = new
            task.department = department
            changed.append(field)
            continue
        if field == "status":
            if new == "in_progress" and task.started_at is None:
                task.started_at = now
            if new == "done":
                task.completed_at = now
            elif old == "done":
                task.completed_at = None
            action = "status_changed"
        elif field == "due_date":
            action = "deadline_changed"
            task.reminder_sent_at = None
        else:
            action = "updated"
        display_old = old.isoformat() if isinstance(old, datetime) else old
        display_new = new.isoformat() if isinstance(new, datetime) else new
        record_history(db, task, actor.full_name, action, field,
                       None if field == "description" else display_old,
                       None if field == "description" else display_new,
                       note="Description updated" if field == "description" else None, user_id=actor.id)
        setattr(task, field, new)
        changed.append(field)
    if changed:
        apply_priority(db, task, actor.full_name, now)
        task.updated_at = now
    return changed


def add_comment(db: Session, task: Task, user: User, text: str) -> TaskHistory:
    return record_history(db, task, user.full_name, "commented", note=text.strip()[:2000], user_id=user.id)


def can_view_task(user: User, task: Task) -> bool:
    if user.role in ("admin", "manager"):
        return True
    return task.assignee_id == user.id or task.created_by_id == user.id


def can_edit_task(user: User, task: Task) -> bool:
    return can_view_task(user, task)


def visible_tasks_filter(user: User):
    if user.role in ("admin", "manager"):
        return None
    return or_(Task.assignee_id == user.id, Task.created_by_id == user.id)


# --------------------------------------------------------------------------- overdue & escalation
def refresh_overdue(db: Session, now: Optional[datetime] = None) -> list[Task]:
    """Update is_overdue flags. Returns tasks that became overdue."""
    now = now or utcnow()
    newly = []
    for task in db.scalars(select(Task).where(Task.status.in_(OPEN_TASK_STATUSES), Task.due_date.is_not(None))):
        overdue = task.due_date is not None and task.due_date < now
        if overdue and not task.is_overdue:
            newly.append(task)
        task.is_overdue = overdue
    return newly


def escalate_overdue(db: Session, actor: str = "Workflow Agent", grace_hours: Optional[int] = None) -> dict[str, Any]:
    grace = grace_hours if grace_hours is not None else settings_service.get_setting(db, "tasks.escalation_grace_hours")
    now = utcnow()
    cutoff = now - timedelta(hours=grace)
    escalated: list[Task] = []
    overdue = list(db.scalars(select(Task).where(Task.status.in_(OPEN_TASK_STATUSES), Task.due_date.is_not(None),
                                                 Task.due_date < cutoff)))
    for task in overdue:
        task.is_overdue = True
        re_escalate = task.escalated and task.escalated_at and task.escalated_at < now - timedelta(hours=48) \
            and task.escalation_level < 3
        if task.escalated and not re_escalate:
            continue
        task.escalated = True
        task.escalation_level += 1
        task.escalated_at = now
        record_history(db, task, actor, "escalated", "escalation_level", task.escalation_level - 1,
                       task.escalation_level, note="Task is overdue and was escalated")
        apply_priority(db, task, actor, now)
        notify_roles(db, ("admin", "manager"), f"Overdue task escalated (level {task.escalation_level})",
                     f"\"{task.title}\" was due {task.due_date:%b %d, %H:%M} UTC and is still open.",
                     type="warning", category="task", link=f"#/tasks?task={task.id}", department_id=task.department_id,
                     dedupe_key=f"escalation:{task.id}:{task.escalation_level}")
        if task.assignee_id:
            notify_user(db, task.assignee_id, "Your task has been escalated",
                        f"\"{task.title}\" is overdue and has been escalated to management.", type="warning",
                        category="task", link=f"#/tasks?task={task.id}")
        escalated.append(task)
    summary = (f"{len(escalated)} overdue task(s) escalated: " + "; ".join(t.title for t in escalated[:5])) \
        if escalated else "No new overdue tasks required escalation"
    return {"overdue_count": len(overdue), "newly_escalated": len(escalated),
            "escalated_task_ids": [t.id for t in escalated], "escalation_summary": summary}


def send_deadline_reminders(db: Session, hours: int) -> int:
    now = utcnow()
    horizon = now + timedelta(hours=hours)
    count = 0
    for task in db.scalars(select(Task).where(Task.status.in_(OPEN_TASK_STATUSES), Task.due_date.is_not(None),
                                              Task.due_date > now, Task.due_date <= horizon,
                                              Task.reminder_sent_at.is_(None), Task.assignee_id.is_not(None))):
        if task.due_date is None or task.assignee_id is None:
            continue
        hours_left = max(1, int((task.due_date - now).total_seconds() // 3600))
        notify_user(db, task.assignee_id, "Upcoming deadline",
                    f"\"{task.title}\" is due in about {hours_left} hour(s).", type="warning", category="task",
                    link=f"#/tasks?task={task.id}")
        task.reminder_sent_at = now
        count += 1
    return count


def source_label(db: Session, task: Task) -> Optional[str]:
    if task.source == "email" and task.source_id:
        email = db.get(Email, task.source_id)
        return f"Email: {email.subject}" if email else None
    if task.source == "document" and task.source_id:
        doc = db.get(Document, task.source_id)
        return f"Document: {doc.original_name}" if doc else None
    return None
