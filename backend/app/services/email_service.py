"""Email ingestion and outbound requests (replies / meetings always require approval)."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import Approval, Email, User
from app.database.session import utcnow
from app.integrations.base import MailMessage
from app.integrations.registry import connected_providers
from app.services import approval_service


def ingest_email(db: Session, *, provider: str, external_id: Optional[str], sender_email: str, sender_name: str,
                 subject: str, body: str, received_at: Optional[datetime] = None, recipients: str = "") -> Optional[Email]:
    """Store an email unless it was already ingested (provider + external id)."""
    if external_id and db.scalar(select(Email.id).where(Email.provider == provider, Email.external_id == external_id)):
        return None
    email = Email(provider=provider, external_id=external_id or f"{provider}-{uuid.uuid4().hex[:12]}",
                  sender_email=sender_email.strip().lower()[:255], sender_name=(sender_name or "")[:150],
                  subject=(subject or "(no subject)")[:500], body=body or "", recipients=recipients or "",
                  received_at=received_at or utcnow(), status="new")
    db.add(email)
    db.flush()
    return email


def ingest_messages(db: Session, provider: str, messages: list[MailMessage]) -> list[Email]:
    created = []
    for m in messages:
        email = ingest_email(db, provider=provider, external_id=m.external_id, sender_email=m.sender_email,
                             sender_name=m.sender_name, subject=m.subject, body=m.body, received_at=m.received_at,
                             recipients=m.recipients)
        if email is not None:
            created.append(email)
    return created


def default_mail_provider(db: Session, email: Optional[Email] = None) -> Optional[str]:
    connected = connected_providers(db, "mail")
    if email is not None and email.provider in connected:
        return email.provider
    return connected[0] if connected else None


def request_reply(db: Session, email: Email, user: User, body: str, subject: Optional[str] = None) -> Approval:
    provider = default_mail_provider(db, email)
    if provider is None:
        raise ValueError("No email integration is connected. Connect Gmail or Outlook in Settings → Integrations.")
    existing = db.scalar(select(Approval).where(Approval.entity_type == "email", Approval.entity_id == email.id,
                                                Approval.action_type == "send_email_reply",
                                                Approval.status == "pending"))
    if existing is not None:
        raise ValueError("A reply for this email is already awaiting approval")
    reply_subject = subject or (email.subject if email.subject.lower().startswith("re:") else f"Re: {email.subject}")
    email.reply_draft = body
    return approval_service.create_approval(
        db, title=f"Send reply to {email.sender_name or email.sender_email}",
        description=f"Reply to \"{email.subject}\" via {provider}. Sending email to an external recipient "
                    f"requires human approval.",
        action_type="send_email_reply", provider=provider,
        payload={"to": [email.sender_email], "subject": reply_subject, "body": body, "email_id": email.id},
        risk_level="medium", requested_by=user.full_name, requested_by_user_id=user.id,
        entity_type="email", entity_id=email.id,
    )


def request_meeting(db: Session, email: Email, user: User, title: str, start: datetime, duration_minutes: int,
                    attendees: list[str]) -> Approval:
    if "google_calendar" not in connected_providers(db, "calendar"):
        raise ValueError("Google Calendar is not connected. Connect it in Settings → Integrations.")
    end = start + timedelta(minutes=duration_minutes)
    return approval_service.create_approval(
        db, title=f"Create calendar event: {title}",
        description=f"Schedule a {duration_minutes}-minute meeting on {start:%a %b %d, %H:%M} UTC with "
                    f"{', '.join(attendees) or 'no attendees'}. Modifying an external calendar requires approval.",
        action_type="create_calendar_event", provider="google_calendar",
        payload={"title": title, "start": start.isoformat() + "Z", "end": end.isoformat() + "Z",
                 "attendees": attendees, "description": f"Requested from email: {email.subject}",
                 "email_id": email.id},
        risk_level="low", requested_by=user.full_name, requested_by_user_id=user.id,
        entity_type="email", entity_id=email.id,
    )
