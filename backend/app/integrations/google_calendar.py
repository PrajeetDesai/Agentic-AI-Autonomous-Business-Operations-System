"""Google Calendar adapter (read-only by default; event creation requires approval and calendar.events)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import httpx

from app.database.session import utcnow
from app.integrations.base import CalendarAdapter, CalendarEvent, IntegrationError

API = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
READ_SCOPES = ["openid", "email", "https://www.googleapis.com/auth/calendar.readonly"]
WRITE_SCOPES = ["https://www.googleapis.com/auth/calendar.events"]


def _parse(value: dict[str, str]) -> datetime:
    """Convert a Google Calendar start/end object to naive UTC."""
    raw = value.get("dateTime") or value["date"]
    dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


class GoogleCalendarAdapter(CalendarAdapter):
    provider = "google_calendar"

    def list_events(self, days: int = 14) -> list[CalendarEvent]:
        now = utcnow()
        params = {"timeMin": now.isoformat() + "Z", "timeMax": (now + timedelta(days=days)).isoformat() + "Z",
                  "singleEvents": "true", "orderBy": "startTime", "maxResults": 50}
        try:
            response = httpx.get(API, params=params, headers=self._headers(), timeout=20)
        except httpx.HTTPError as exc:
            raise IntegrationError(f"Google Calendar request failed: {exc}") from exc
        if response.status_code >= 400:
            raise IntegrationError(f"Google Calendar error {response.status_code}: {response.text[:200]}")
        events = []
        for item in response.json().get("items", []):
            if "start" not in item or "end" not in item:
                continue
            events.append(CalendarEvent(
                external_id=item["id"], title=item.get("summary", "(untitled)"), start=_parse(item["start"]),
                end=_parse(item["end"]), location=item.get("location", ""), description=item.get("description", ""),
                attendees=[a.get("email", "") for a in item.get("attendees", [])]))
        return events

    def create_event(self, title: str, start: datetime, end: datetime, description: str = "",
                     attendees: Optional[list[str]] = None) -> dict[str, Any]:
        self.require_write()
        body = {"summary": title, "description": description,
                "start": {"dateTime": start.isoformat() + "Z"}, "end": {"dateTime": end.isoformat() + "Z"},
                "attendees": [{"email": a} for a in attendees or []]}
        try:
            response = httpx.post(API, json=body, headers=self._headers(), timeout=20)
        except httpx.HTTPError as exc:
            raise IntegrationError(f"Google Calendar create failed: {exc}") from exc
        if response.status_code >= 400:
            raise IntegrationError(f"Google Calendar create error {response.status_code}: {response.text[:200]}")
        data = response.json()
        return {"event_id": data.get("id"), "html_link": data.get("htmlLink"), "provider": self.provider}
