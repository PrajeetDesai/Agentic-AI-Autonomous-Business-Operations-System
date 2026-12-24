"""In-app notifications with optional de-duplication."""
from __future__ import annotations

from datetime import timedelta
from typing import Iterable, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import Notification, User
from app.database.session import utcnow


def notify_user(
    db: Session,
    user_id: int,
    title: str,
    message: str = "",
    *,
    type: str = "info",
    category: str = "system",
    link: Optional[str] = None,
    dedupe_key: Optional[str] = None,
    dedupe_hours: float = 6,
) -> Optional[Notification]:
    """Create a notification. When dedupe_key is given, skip if an identical key exists recently."""
    if dedupe_key:
        since = utcnow() - timedelta(hours=dedupe_hours)
        exists = db.scalar(
            select(Notification.id).where(
                Notification.user_id == user_id,
                Notification.dedupe_key == dedupe_key,
                Notification.created_at >= since,
            ).limit(1)
        )
        if exists:
            return None
    notification = Notification(
        user_id=user_id, title=title[:255], message=message[:2000], type=type,
        category=category, link=link, dedupe_key=dedupe_key,
    )
    db.add(notification)
    return notification


def users_with_roles(db: Session, roles: Iterable[str], department_id: Optional[int] = None) -> list[User]:
    stmt = select(User).where(User.is_active.is_(True), User.role.in_(list(roles)))
    users = list(db.scalars(stmt))
    if department_id is not None:
        # Admins always receive role-wide notifications; managers only for their department
        users = [u for u in users if u.role == "admin" or u.department_id == department_id or u.department_id is None]
    return users


def notify_roles(
    db: Session,
    roles: Iterable[str],
    title: str,
    message: str = "",
    *,
    type: str = "info",
    category: str = "system",
    link: Optional[str] = None,
    department_id: Optional[int] = None,
    dedupe_key: Optional[str] = None,
    dedupe_hours: float = 6,
    exclude_user_id: Optional[int] = None,
) -> int:
    count = 0
    for user in users_with_roles(db, roles, department_id):
        if exclude_user_id and user.id == exclude_user_id:
            continue
        created = notify_user(db, user.id, title, message, type=type, category=category, link=link,
                              dedupe_key=dedupe_key, dedupe_hours=dedupe_hours)
        if created is not None:
            count += 1
    return count


def notify_leadership(db: Session, title: str, message: str = "", **kwargs) -> int:
    return notify_roles(db, ("admin", "manager"), title, message, **kwargs)
