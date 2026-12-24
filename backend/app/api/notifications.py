"""In-app notification endpoints for the current user."""
from __future__ import annotations

from typing import Any, Optional, cast

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import CursorResult, func, select, update
from sqlalchemy.orm import Session

from app.api.helpers import paginate
from app.core.deps import get_current_user, get_db
from app.database.models import Notification, User
from app.schemas.serializers import notification_out

router = APIRouter(prefix="/notifications", tags=["notifications"])


def _own(db: Session, notification_id: int, user: User) -> Notification:
    n = db.get(Notification, notification_id)
    if n is None or n.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Notification not found")
    return n


@router.get("")
def list_notifications(
    unread_only: bool = False,
    category: Optional[str] = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    stmt = select(Notification).where(Notification.user_id == user.id)
    if unread_only:
        stmt = stmt.where(Notification.is_read.is_(False))
    if category:
        stmt = stmt.where(Notification.category == category)
    rows, total = paginate(db, stmt, page, page_size, (Notification.created_at.desc(), Notification.id.desc()))
    unread = db.scalar(select(func.count(Notification.id)).where(Notification.user_id == user.id,
                                                                 Notification.is_read.is_(False))) or 0
    return {"items": [notification_out(n) for n in rows], "total": total, "unread": unread, "page": page,
            "page_size": page_size}


@router.get("/unread-count")
def unread_count(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    count = db.scalar(select(func.count(Notification.id)).where(Notification.user_id == user.id,
                                                                Notification.is_read.is_(False))) or 0
    return {"unread": count}


@router.post("/read-all")
def mark_all_read(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    result = cast(CursorResult[Any], db.execute(update(Notification).where(Notification.user_id == user.id, Notification.is_read.is_(False))
                        .values(is_read=True)))
    db.commit()
    return {"updated": result.rowcount or 0}


@router.post("/{notification_id}/read")
def mark_read(notification_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    n = _own(db, notification_id, user)
    n.is_read = True
    db.commit()
    return notification_out(n)


@router.delete("/{notification_id}")
def delete_notification(notification_id: int, user: User = Depends(get_current_user),
                        db: Session = Depends(get_db)) -> dict:
    n = _own(db, notification_id, user)
    db.delete(n)
    db.commit()
    return {"message": "Notification deleted"}
