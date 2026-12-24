"""Integration adapter interfaces.

Adapters default to read-only access. Write methods (sending email, creating calendar events,
uploading files) call ``require_write`` and are only invoked by the approval execution path,
so every external modification is backed by an approved, signed approval record.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional

from app.database.models import IntegrationConnection


class IntegrationError(Exception):
    pass


@dataclass
class MailMessage:
    external_id: str
    sender_email: str
    sender_name: str
    subject: str
    body: str
    received_at: datetime
    recipients: str = ""


@dataclass
class RemoteFile:
    external_id: str
    name: str
    mime_type: str
    modified_at: Optional[datetime] = None
    size: Optional[int] = None


@dataclass
class CalendarEvent:
    external_id: str
    title: str
    start: datetime
    end: datetime
    location: str = ""
    description: str = ""
    attendees: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {"external_id": self.external_id, "title": self.title, "start": self.start.isoformat() + "Z",
                "end": self.end.isoformat() + "Z", "location": self.location, "description": self.description,
                "attendees": self.attendees}


class IntegrationAdapter:
    provider: str = ""
    category: str = ""
    is_mock: bool = False

    def __init__(self, connection: IntegrationConnection, access_token: Optional[str] = None) -> None:
        self.connection = connection
        self.access_token = access_token

    def require_write(self) -> None:
        if not self.is_mock and self.connection.access_mode != "read_write":
            raise IntegrationError(
                f"The {self.provider} connection is read-only. An administrator must enable read-write access "
                "in Settings → Integrations and reconnect before external records can be modified.")

    def _headers(self) -> dict[str, str]:
        if not self.access_token:
            raise IntegrationError(f"No access token for {self.provider}; reconnect the integration")
        return {"Authorization": f"Bearer {self.access_token}"}


class MailAdapter(IntegrationAdapter):
    category = "mail"

    def list_messages(self, limit: int = 10) -> list[MailMessage]:  # pragma: no cover - interface
        raise NotImplementedError

    def send_message(self, to: list[str], subject: str, body: str) -> dict[str, Any]:  # pragma: no cover
        raise NotImplementedError


class StorageAdapter(IntegrationAdapter):
    category = "storage"

    def list_files(self, limit: int = 20) -> list[RemoteFile]:  # pragma: no cover - interface
        raise NotImplementedError

    def download_file(self, remote: RemoteFile) -> tuple[str, bytes]:  # pragma: no cover - interface
        raise NotImplementedError


class CalendarAdapter(IntegrationAdapter):
    category = "calendar"

    def list_events(self, days: int = 14) -> list[CalendarEvent]:  # pragma: no cover - interface
        raise NotImplementedError

    def create_event(self, title: str, start: datetime, end: datetime, description: str = "",
                     attendees: Optional[list[str]] = None) -> dict[str, Any]:  # pragma: no cover - interface
        raise NotImplementedError
