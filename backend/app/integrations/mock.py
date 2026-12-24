"""Mock integration providers: realistic offline behaviour, no credentials or network access."""
from __future__ import annotations

import random
import uuid
from datetime import datetime, timedelta
from typing import Any, Optional

from app.database.session import utcnow
from app.integrations.base import CalendarAdapter, CalendarEvent, MailAdapter, MailMessage, RemoteFile, StorageAdapter
from app.integrations.sample_data import (
    SAMPLE_EMAILS, sample_calendar_events, sample_drive_content, sample_drive_files,
)


def _update_settings(adapter, **changes: Any) -> None:
    settings = dict(adapter.connection.settings or {})
    settings.update(changes)
    adapter.connection.settings = settings  # reassign so SQLAlchemy persists the JSON change


class MockMailAdapter(MailAdapter):
    is_mock = True

    def __init__(self, connection, access_token=None, provider: str = "gmail") -> None:
        super().__init__(connection, access_token)
        self.provider = provider

    def list_messages(self, limit: int = 5) -> list[MailMessage]:
        cursor = int((self.connection.settings or {}).get("mock_cursor", 0))
        now = utcnow()
        rng = random.Random(cursor + len(self.provider))
        messages = []
        for i in range(limit):
            sample = SAMPLE_EMAILS[(cursor + i) % len(SAMPLE_EMAILS)]
            messages.append(MailMessage(
                external_id=f"mock-{self.provider}-{cursor + i}-{uuid.uuid4().hex[:8]}",
                sender_email=sample["sender_email"], sender_name=sample["sender_name"],
                subject=sample["subject"], body=sample["body"],
                received_at=now - timedelta(minutes=rng.randint(1, 90) + i * 7),
                recipients="operations@opspilot.local"))
        _update_settings(self, mock_cursor=cursor + limit)
        return messages

    def send_message(self, to: list[str], subject: str, body: str) -> dict[str, Any]:
        self.require_write()
        message_id = f"mock-sent-{uuid.uuid4().hex[:12]}"
        sent = list((self.connection.settings or {}).get("sent", []))[-19:]
        sent.append({"message_id": message_id, "to": to, "subject": subject, "sent_at": utcnow().isoformat() + "Z"})
        _update_settings(self, sent=sent)
        return {"message_id": message_id, "provider": self.provider, "recipients": to, "simulated": True,
                "note": "Delivered to the mock outbox (no real email was sent)"}


class MockDriveAdapter(StorageAdapter):
    provider = "google_drive"
    is_mock = True

    def list_files(self, limit: int = 20) -> list[RemoteFile]:
        now = utcnow()
        return [RemoteFile(external_id=f["external_id"], name=f["name"], mime_type=f["mime_type"],
                           modified_at=f["modified_at"]) for f in sample_drive_files(now)][:limit]

    def download_file(self, remote: RemoteFile) -> tuple[str, bytes]:
        return remote.name, sample_drive_content(remote.external_id, utcnow())


class MockCalendarAdapter(CalendarAdapter):
    provider = "google_calendar"
    is_mock = True

    def list_events(self, days: int = 14) -> list[CalendarEvent]:
        now = utcnow()
        horizon = now + timedelta(days=days)
        events = []
        for e in sample_calendar_events(now):
            events.append(CalendarEvent(external_id=e["external_id"], title=e["title"], start=e["start"],
                                        end=e["start"] + timedelta(minutes=e["duration"]), location=e["location"],
                                        attendees=e["attendees"]))
        for e in (self.connection.settings or {}).get("events", []):
            start = datetime.fromisoformat(e["start"].rstrip("Z"))
            events.append(CalendarEvent(external_id=e["external_id"], title=e["title"], start=start,
                                        end=datetime.fromisoformat(e["end"].rstrip("Z")),
                                        description=e.get("description", ""), attendees=e.get("attendees", [])))
        return sorted([e for e in events if now - timedelta(hours=1) <= e.start <= horizon], key=lambda e: e.start)

    def create_event(self, title: str, start: datetime, end: datetime, description: str = "",
                     attendees: Optional[list[str]] = None) -> dict[str, Any]:
        self.require_write()
        event_id = f"mock-cal-{uuid.uuid4().hex[:10]}"
        events = list((self.connection.settings or {}).get("events", []))[-49:]
        events.append({"external_id": event_id, "title": title, "start": start.isoformat() + "Z",
                       "end": end.isoformat() + "Z", "description": description, "attendees": attendees or []})
        _update_settings(self, events=events)
        return {"event_id": event_id, "provider": self.provider, "simulated": True,
                "note": "Created in the mock calendar (no real calendar was modified)"}
