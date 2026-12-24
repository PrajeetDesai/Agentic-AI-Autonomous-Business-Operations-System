"""Integration provider registry: metadata and adapter resolution (mock vs. live)."""
from __future__ import annotations

from typing import Any, Optional, TypeVar

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import IntegrationConnection
from app.integrations import gmail, google_calendar, google_drive, oauth, outlook
from app.integrations.base import IntegrationAdapter, IntegrationError
from app.integrations.mock import MockCalendarAdapter, MockDriveAdapter, MockMailAdapter

PROVIDERS: dict[str, dict[str, Any]] = {
    "gmail": {
        "display_name": "Gmail", "category": "mail", "oauth_provider": "google",
        "description": "Read inbox messages for AI triage. Sending replies requires approval and read-write access.",
        "read_scopes": gmail.READ_SCOPES, "write_scopes": gmail.WRITE_SCOPES, "live": gmail.GmailAdapter,
    },
    "outlook": {
        "display_name": "Microsoft Outlook", "category": "mail", "oauth_provider": "microsoft",
        "description": "Read Outlook mail through Microsoft Graph. Sending requires approval and read-write access.",
        "read_scopes": outlook.READ_SCOPES, "write_scopes": outlook.WRITE_SCOPES, "live": outlook.OutlookAdapter,
    },
    "google_drive": {
        "display_name": "Google Drive", "category": "storage", "oauth_provider": "google",
        "description": "Import PDF, DOCX, XLSX, CSV and TXT files for document intelligence (read-only).",
        "read_scopes": google_drive.READ_SCOPES, "write_scopes": google_drive.WRITE_SCOPES,
        "live": google_drive.GoogleDriveAdapter,
    },
    "google_calendar": {
        "display_name": "Google Calendar", "category": "calendar", "oauth_provider": "google",
        "description": "View upcoming events. Creating meetings requires approval and read-write access.",
        "read_scopes": google_calendar.READ_SCOPES, "write_scopes": google_calendar.WRITE_SCOPES,
        "live": google_calendar.GoogleCalendarAdapter,
    },
}


def provider_meta(provider: str) -> dict[str, Any]:
    meta = PROVIDERS.get(provider)
    if meta is None:
        raise IntegrationError(f"Unknown integration provider '{provider}'")
    return meta


def public_meta(provider: str) -> dict[str, Any]:
    meta = provider_meta(provider)
    return {
        "display_name": meta["display_name"], "category": meta["category"], "description": meta["description"],
        "oauth_provider": meta["oauth_provider"], "oauth_configured": oauth.is_configured(meta["oauth_provider"]),
        "read_scopes": meta["read_scopes"], "write_scopes": meta["write_scopes"],
    }


def get_connection(db: Session, provider: str) -> Optional[IntegrationConnection]:
    return db.scalar(select(IntegrationConnection).where(IntegrationConnection.provider == provider))


def get_adapter(db: Session, provider: str) -> IntegrationAdapter:
    meta = provider_meta(provider)
    conn = get_connection(db, provider)
    if conn is None or conn.status != "connected":
        raise IntegrationError(f"{meta['display_name']} is not connected")
    if conn.mode == "mock":
        if meta["category"] == "mail":
            return MockMailAdapter(conn, provider=provider)
        if meta["category"] == "storage":
            return MockDriveAdapter(conn)
        return MockCalendarAdapter(conn)
    token = oauth.get_access_token(db, conn, meta["oauth_provider"])
    return meta["live"](conn, token)


AdapterT = TypeVar("AdapterT", bound=IntegrationAdapter)


def get_typed_adapter(db: Session, provider: str, kind: type[AdapterT]) -> AdapterT:
    """get_adapter, checked to be the adapter kind the caller needs (mail, storage or calendar)."""
    adapter = get_adapter(db, provider)
    if not isinstance(adapter, kind):
        raise IntegrationError(f"{provider_meta(provider)['display_name']} does not support this action")
    return adapter


def connected_providers(db: Session, category: Optional[str] = None) -> list[str]:
    rows = db.scalars(select(IntegrationConnection).where(IntegrationConnection.status == "connected"))
    return [c.provider for c in rows if c.provider in PROVIDERS and
            (category is None or PROVIDERS[c.provider]["category"] == category)]
