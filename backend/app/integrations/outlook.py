"""Microsoft Outlook adapter via Microsoft Graph (read-only by default; Mail.Send for approved sends)."""
from __future__ import annotations

from datetime import datetime
from typing import Any

import httpx

from app.integrations.base import IntegrationError, MailAdapter, MailMessage

GRAPH = "https://graph.microsoft.com/v1.0"
READ_SCOPES = ["offline_access", "User.Read", "Mail.Read"]
WRITE_SCOPES = ["Mail.Send"]


class OutlookAdapter(MailAdapter):
    provider = "outlook"

    def list_messages(self, limit: int = 10) -> list[MailMessage]:
        params = {"$top": limit, "$orderby": "receivedDateTime desc",
                  "$select": "id,subject,from,toRecipients,receivedDateTime,body,bodyPreview"}
        headers = {**self._headers(), "Prefer": 'outlook.body-content-type="text"'}
        try:
            response = httpx.get(f"{GRAPH}/me/mailFolders/inbox/messages", params=params, headers=headers, timeout=20)
        except httpx.HTTPError as exc:
            raise IntegrationError(f"Microsoft Graph request failed: {exc}") from exc
        if response.status_code >= 400:
            raise IntegrationError(f"Microsoft Graph error {response.status_code}: {response.text[:200]}")
        messages = []
        for item in response.json().get("value", []):
            sender = (item.get("from") or {}).get("emailAddress", {})
            received = datetime.fromisoformat(item["receivedDateTime"].replace("Z", "+00:00")).replace(tzinfo=None)
            recipients = ", ".join(r.get("emailAddress", {}).get("address", "") for r in item.get("toRecipients", []))
            messages.append(MailMessage(
                external_id=item["id"], sender_email=sender.get("address", "unknown@unknown"),
                sender_name=sender.get("name", ""), subject=item.get("subject") or "(no subject)",
                body=(item.get("body") or {}).get("content") or item.get("bodyPreview", ""),
                received_at=received, recipients=recipients))
        return messages

    def send_message(self, to: list[str], subject: str, body: str) -> dict[str, Any]:
        self.require_write()
        payload = {"message": {"subject": subject, "body": {"contentType": "Text", "content": body},
                               "toRecipients": [{"emailAddress": {"address": addr}} for addr in to]},
                   "saveToSentItems": True}
        try:
            response = httpx.post(f"{GRAPH}/me/sendMail", json=payload, headers=self._headers(), timeout=20)
        except httpx.HTTPError as exc:
            raise IntegrationError(f"Outlook send failed: {exc}") from exc
        if response.status_code >= 400:
            raise IntegrationError(f"Outlook send error {response.status_code}: {response.text[:200]}")
        return {"message_id": response.headers.get("request-id"), "provider": self.provider, "recipients": to}
