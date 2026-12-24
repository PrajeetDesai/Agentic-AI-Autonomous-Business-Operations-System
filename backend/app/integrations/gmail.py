"""Gmail API adapter (read-only by default; sending requires an approved request and gmail.send scope)."""
from __future__ import annotations

import base64
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import parseaddr, parsedate_to_datetime
from typing import Any

import httpx

from app.integrations.base import IntegrationError, MailAdapter, MailMessage

API = "https://gmail.googleapis.com/gmail/v1/users/me"
READ_SCOPES = ["openid", "email", "https://www.googleapis.com/auth/gmail.readonly"]
WRITE_SCOPES = ["https://www.googleapis.com/auth/gmail.send"]


def _decode(data: str) -> str:
    padded = data + "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(padded.encode()).decode("utf-8", errors="replace")


def _extract_body(payload: dict[str, Any]) -> str:
    if payload.get("mimeType") == "text/plain" and payload.get("body", {}).get("data"):
        return _decode(payload["body"]["data"])
    for part in payload.get("parts", []) or []:
        text = _extract_body(part)
        if text:
            return text
    if payload.get("body", {}).get("data"):
        return _decode(payload["body"]["data"])
    return ""


class GmailAdapter(MailAdapter):
    provider = "gmail"

    def _get(self, url: str, params: dict | None = None) -> dict[str, Any]:
        try:
            response = httpx.get(url, params=params, headers=self._headers(), timeout=20)
        except httpx.HTTPError as exc:
            raise IntegrationError(f"Gmail request failed: {exc}") from exc
        if response.status_code >= 400:
            raise IntegrationError(f"Gmail API error {response.status_code}: {response.text[:200]}")
        return response.json()

    def list_messages(self, limit: int = 10) -> list[MailMessage]:
        listing = self._get(f"{API}/messages", {"maxResults": limit, "q": "in:inbox newer_than:14d"})
        messages = []
        for item in listing.get("messages", [])[:limit]:
            data = self._get(f"{API}/messages/{item['id']}", {"format": "full"})
            headers = {h["name"].lower(): h["value"] for h in data.get("payload", {}).get("headers", [])}
            name, address = parseaddr(headers.get("from", ""))
            try:
                received = parsedate_to_datetime(headers["date"]).astimezone(timezone.utc).replace(tzinfo=None)
            except (KeyError, TypeError, ValueError):
                received = datetime.fromtimestamp(int(data.get("internalDate", "0")) / 1000, tz=timezone.utc).replace(tzinfo=None)
            messages.append(MailMessage(
                external_id=data["id"], sender_email=address or "unknown@unknown", sender_name=name,
                subject=headers.get("subject", "(no subject)"), body=_extract_body(data.get("payload", {})) or
                data.get("snippet", ""), received_at=received, recipients=headers.get("to", "")))
        return messages

    def send_message(self, to: list[str], subject: str, body: str) -> dict[str, Any]:
        self.require_write()
        message = EmailMessage()
        message["To"] = ", ".join(to)
        message["Subject"] = subject
        message.set_content(body)
        raw = base64.urlsafe_b64encode(message.as_bytes()).decode()
        try:
            response = httpx.post(f"{API}/messages/send", json={"raw": raw}, headers=self._headers(), timeout=20)
        except httpx.HTTPError as exc:
            raise IntegrationError(f"Gmail send failed: {exc}") from exc
        if response.status_code >= 400:
            raise IntegrationError(f"Gmail send error {response.status_code}: {response.text[:200]}")
        return {"message_id": response.json().get("id"), "provider": self.provider, "recipients": to}
