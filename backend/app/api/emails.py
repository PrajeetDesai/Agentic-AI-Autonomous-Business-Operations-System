"""Email Intelligence endpoints: inbox, AI analysis, task conversion, replies and meetings (approval-gated)."""
from __future__ import annotations

from collections import Counter
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.helpers import get_or_404, paginate, run_agent, split_csv
from app.core.deps import get_current_user, get_db, require_permissions
from app.database.models import Approval, Email, Task, User
from app.integrations.base import IntegrationError
from app.integrations.registry import connected_providers
from app.schemas.requests import EmailCreate, EmailProcessRequest, MeetingRequest, ReplyDraftUpdate, ReplyRequest
from app.schemas.serializers import approval_out, email_out, task_out
from app.services import email_service, integration_service
from app.services.approval_service import ApprovalError
from app.services.log_service import log_user_action
from app.workflows import events

router = APIRouter(prefix="/emails", tags=["emails"])


def _scope(stmt, user: User):
    """Employees see the inbox of their own department only."""
    if user.role == "employee":
        stmt = stmt.where(Email.department_id == user.department_id)
    return stmt


def _get_email(db: Session, email_id: int, user: User) -> Email:
    email = get_or_404(db, Email, email_id, "Email")
    if user.role == "employee" and email.department_id != user.department_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have access to this email")
    return email


def _create_tasks(db: Session, email_ids: list[int], user: User) -> dict:
    result = run_agent(db, "task", {"action": "create_from_emails", "email_ids": email_ids, "auto_assign": True}, user)
    if result["created_task_ids"]:
        events.emit(db, "task.created", {"task_ids": result["created_task_ids"], "task_count": result["tasks_created"],
                                         "unassigned_count": result["unassigned_count"], "source": "email"},
                    user_id=user.id)
    return result


@router.get("")
def list_emails(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    category: Optional[str] = None,
    urgent: Optional[bool] = None,
    department_id: Optional[int] = None,
    search: Optional[str] = Query(default=None, max_length=100),
    include_archived: bool = False,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    user: User = Depends(require_permissions("emails:read")),
    db: Session = Depends(get_db),
) -> dict:
    stmt = _scope(select(Email), user)
    statuses = split_csv(status_filter)
    if statuses:
        stmt = stmt.where(Email.status.in_(statuses))
    elif not include_archived:
        stmt = stmt.where(Email.status != "archived")
    if category:
        stmt = stmt.where(Email.category.in_(split_csv(category)))
    if urgent is not None:
        stmt = stmt.where(Email.is_urgent.is_(urgent))
    if department_id:
        stmt = stmt.where(Email.department_id == department_id)
    if search:
        like = f"%{search.strip().lower()}%"
        stmt = stmt.where(or_(func.lower(Email.subject).like(like), func.lower(Email.sender_email).like(like),
                              func.lower(Email.sender_name).like(like), func.lower(Email.body).like(like)))
    rows, total = paginate(db, stmt, page, page_size, (Email.received_at.desc(), Email.id.desc()))
    return {"items": [email_out(e, include_body=False) for e in rows], "total": total, "page": page,
            "page_size": page_size}


@router.get("/stats")
def email_stats(user: User = Depends(require_permissions("emails:read")), db: Session = Depends(get_db)) -> dict:
    emails = list(db.scalars(_scope(select(Email), user)))
    active = [e for e in emails if e.status != "archived"]
    return {
        "total": len(active),
        "new": sum(1 for e in active if e.status == "new"),
        "processed": sum(1 for e in active if e.status in ("processed", "replied")),
        "failed": sum(1 for e in active if e.status == "failed"),
        "urgent": sum(1 for e in active if e.is_urgent and e.status != "replied"),
        "requires_action": sum(1 for e in active if e.requires_action and e.status != "replied"),
        "replied": sum(1 for e in active if e.status == "replied"),
        "archived": len(emails) - len(active),
        "tasks_created": sum(e.tasks_created or 0 for e in emails),
        "by_category": dict(Counter(e.category for e in active if e.category)),
        "by_sentiment": dict(Counter(e.sentiment for e in active if e.sentiment)),
        "connected_providers": connected_providers(db, "mail"),
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def import_email(payload: EmailCreate, user: User = Depends(require_permissions("emails:process")),
                 db: Session = Depends(get_db)) -> dict:
    email = email_service.ingest_email(db, provider="manual", external_id=None, sender_email=payload.sender_email,
                                       sender_name=payload.sender_name or "", subject=payload.subject.strip(),
                                       body=payload.body, received_at=payload.received_at)
    if email is None:  # only possible for a duplicate external id, which manual imports never have
        raise HTTPException(status.HTTP_409_CONFLICT, "This email has already been imported")
    log_user_action(db, user, "email.imported", f"Imported email \"{email.subject}\"", entity_type="email",
                    entity_id=email.id)
    db.commit()
    run_ids: list[int] = []
    if payload.process_now:
        run_ids = events.emit(db, "email.received", {"email_ids": [email.id], "email_count": 1, "provider": "manual"},
                              user_id=user.id)
        if not run_ids:  # automation disabled or no active workflow: analyse directly
            run_agent(db, "email", {"email_ids": [email.id]}, user)
    db.refresh(email)
    return {"email": email_out(email), "workflow_run_ids": run_ids}


@router.post("/sync")
def sync_inbox(user: User = Depends(require_permissions("emails:process")), db: Session = Depends(get_db)) -> dict:
    providers = connected_providers(db, "mail")
    if not providers:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "No email integration is connected. Connect Gmail or Outlook in Settings → Integrations.")
    results, errors = [], []
    for provider in providers:
        try:
            results.append(integration_service.sync(db, provider, user))
        except IntegrationError as exc:
            errors.append({"provider": provider, "error": str(exc)})
    imported = sum(r["imported"] for r in results)
    return {"imported": imported, "results": results, "errors": errors,
            "message": f"Imported {imported} new email(s)" + (f"; {len(errors)} provider(s) failed" if errors else "")}


@router.post("/process")
def process_emails(payload: EmailProcessRequest, user: User = Depends(require_permissions("emails:process")),
                   db: Session = Depends(get_db)) -> dict:
    agent_payload = {"email_ids": payload.email_ids} if payload.email_ids else {}
    analysis = run_agent(db, "email", agent_payload, user)
    tasks = None
    if payload.create_tasks and analysis["actionable_email_ids"]:
        tasks = _create_tasks(db, analysis["actionable_email_ids"], user)
    message = analysis["summary"] + (f". {tasks['summary']}" if tasks else "")
    return {"message": message, "analysis": analysis, "tasks": tasks}


@router.get("/{email_id}")
def get_email(email_id: int, user: User = Depends(require_permissions("emails:read")),
              db: Session = Depends(get_db)) -> dict:
    email = _get_email(db, email_id, user)
    data = email_out(email)
    data["tasks"] = [task_out(t) for t in db.scalars(select(Task).where(Task.source == "email",
                                                                         Task.source_id == email.id))]
    data["approvals"] = [approval_out(a) for a in db.scalars(
        select(Approval).where(Approval.entity_type == "email", Approval.entity_id == email.id)
        .order_by(Approval.created_at.desc()))]
    data["mail_connected"] = bool(connected_providers(db, "mail"))
    data["calendar_connected"] = "google_calendar" in connected_providers(db, "calendar")
    return data


@router.post("/{email_id}/analyze")
def analyze_email(email_id: int, user: User = Depends(require_permissions("emails:process")),
                  db: Session = Depends(get_db)) -> dict:
    email = _get_email(db, email_id, user)
    result = run_agent(db, "email", {"email_ids": [email.id], "force": True}, user)
    db.refresh(email)
    if email.status == "failed":
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Analysis failed: {email.error}")
    return {"message": result["summary"], "email": email_out(email)}


@router.post("/{email_id}/create-tasks")
def create_tasks(email_id: int, user: User = Depends(require_permissions("emails:process")),
                 db: Session = Depends(get_db)) -> dict:
    email = _get_email(db, email_id, user)
    if email.status in ("new", "failed"):
        run_agent(db, "email", {"email_ids": [email.id]}, user)
        db.refresh(email)
    if not email.requires_action or not email.action_items:
        return {"message": "No action items were found in this email", "tasks_created": 0, "created_task_ids": [],
                "duplicates_skipped": 0}
    result = _create_tasks(db, [email.id], user)
    return {"message": result["summary"], "tasks_created": result["tasks_created"],
            "created_task_ids": result["created_task_ids"], "duplicates_skipped": result["duplicates_skipped"],
            "duplicates": result["duplicates"]}


@router.put("/{email_id}/reply-draft")
def update_reply_draft(email_id: int, payload: ReplyDraftUpdate, user: User = Depends(require_permissions("emails:reply")),
                       db: Session = Depends(get_db)) -> dict:
    email = _get_email(db, email_id, user)
    email.reply_draft = payload.body
    log_user_action(db, user, "email.draft_updated", f"Edited reply draft for \"{email.subject}\"",
                    entity_type="email", entity_id=email.id)
    db.commit()
    return email_out(email)


@router.post("/{email_id}/send-reply", status_code=status.HTTP_202_ACCEPTED)
def send_reply(email_id: int, payload: ReplyRequest, user: User = Depends(require_permissions("emails:reply")),
               db: Session = Depends(get_db)) -> dict:
    """Sending is an external action: it creates an approval request instead of sending immediately."""
    email = _get_email(db, email_id, user)
    try:
        approval = email_service.request_reply(db, email, user, payload.body, payload.subject)
    except (ValueError, ApprovalError) as exc:
        db.rollback()
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    db.commit()
    return {"message": "Reply submitted for approval. It will be sent once an approver signs off.",
            "approval": approval_out(approval)}


@router.post("/{email_id}/schedule-meeting", status_code=status.HTTP_202_ACCEPTED)
def schedule_meeting(email_id: int, payload: MeetingRequest, user: User = Depends(require_permissions("emails:reply")),
                     db: Session = Depends(get_db)) -> dict:
    email = _get_email(db, email_id, user)
    attendees = payload.attendees or [email.sender_email]
    try:
        approval = email_service.request_meeting(db, email, user, payload.title, payload.start,
                                                 payload.duration_minutes, attendees)
    except (ValueError, ApprovalError) as exc:
        db.rollback()
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    db.commit()
    return {"message": "Meeting request submitted for approval.", "approval": approval_out(approval)}


@router.post("/{email_id}/archive")
def toggle_archive(email_id: int, user: User = Depends(require_permissions("emails:process")),
                   db: Session = Depends(get_db)) -> dict:
    email = _get_email(db, email_id, user)
    if email.status == "archived":
        email.status = "processed" if email.processed_at else "new"
        action, verb = "email.restored", "Restored"
    else:
        email.status = "archived"
        action, verb = "email.archived", "Archived"
    log_user_action(db, user, action, f"{verb} email \"{email.subject}\"", entity_type="email", entity_id=email.id)
    db.commit()
    return email_out(email, include_body=False)


@router.delete("/{email_id}")
def delete_email(email_id: int, user: User = Depends(require_permissions("emails:process")),
                 db: Session = Depends(get_db)) -> dict:
    email = _get_email(db, email_id, user)
    pending = db.scalar(select(func.count(Approval.id)).where(Approval.entity_type == "email",
                                                              Approval.entity_id == email.id,
                                                              Approval.status == "pending"))
    if pending:
        raise HTTPException(status.HTTP_409_CONFLICT, "This email has pending approval requests; resolve them first")
    subject = email.subject
    db.delete(email)
    log_user_action(db, user, "email.deleted", f"Deleted email \"{subject}\"", entity_type="email", entity_id=email_id)
    db.commit()
    return {"message": f"Email \"{subject}\" deleted"}
