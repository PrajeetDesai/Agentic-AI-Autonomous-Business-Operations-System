"""External integration management: connections, OAuth, synchronisation and approved write actions."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import TokenError, create_signed_token, decode_token
from app.database.models import Approval, Document, Email, IntegrationConnection, User
from app.database.session import utcnow
from app.integrations import oauth
from app.integrations.base import CalendarAdapter, IntegrationError, MailAdapter, StorageAdapter
from app.integrations.registry import PROVIDERS, get_adapter, get_connection, get_typed_adapter, provider_meta, public_meta
from app.schemas.serializers import integration_out
from app.services import document_service, email_service
from app.services.log_service import log_event, log_user_action

WRITE_ACTIONS = {"send_email", "send_email_reply", "create_calendar_event"}


def list_integrations(db: Session) -> list[dict[str, Any]]:
    return [integration_out(get_connection(db, p), p, public_meta(p)) for p in PROVIDERS]


def _connection(db: Session, provider: str) -> IntegrationConnection:
    provider_meta(provider)
    conn = get_connection(db, provider)
    if conn is None:
        conn = IntegrationConnection(provider=provider, status="disconnected", mode="mock", access_mode="read_only")
        db.add(conn)
        db.flush()
    return conn


def connect(db: Session, provider: str, mode: str, user: User) -> dict[str, Any]:
    meta = provider_meta(provider)
    conn = _connection(db, provider)
    if mode == "mock":
        conn.status, conn.mode, conn.last_error = "connected", "mock", None
        conn.account_email = f"demo-{provider}@opspilot.local"
        conn.scopes = list(meta["read_scopes"]) + (list(meta["write_scopes"]) if conn.access_mode == "read_write" else [])
        conn.connected_by_id = user.id
        log_user_action(db, user, "integration.connected", f"Connected {meta['display_name']} (mock provider)",
                        entity_type="integration")
        db.commit()
        return {"status": "connected", "mode": "mock", "message": f"{meta['display_name']} connected in mock mode"}
    if mode != "live":
        raise IntegrationError("mode must be 'mock' or 'live'")
    if not oauth.is_configured(meta["oauth_provider"]):
        raise IntegrationError(
            f"OAuth credentials for {meta['oauth_provider'].capitalize()} are not configured. Set the client ID and "
            "secret environment variables, or connect in mock mode.")
    scopes = list(meta["read_scopes"]) + (list(meta["write_scopes"]) if conn.access_mode == "read_write" else [])
    state = create_signed_token({"provider": provider, "uid": user.id}, "oauth_state", expires_minutes=10)
    db.commit()
    return {"status": "authorization_required",
            "authorization_url": oauth.authorization_url(meta["oauth_provider"], provider, scopes, state)}


def _fetch_account_email(oauth_provider: str, token: str) -> Optional[str]:
    url = "https://openidconnect.googleapis.com/v1/userinfo" if oauth_provider == "google" \
        else "https://graph.microsoft.com/v1.0/me"
    try:
        response = httpx.get(url, headers={"Authorization": f"Bearer {token}"}, timeout=15)
        data = response.json() if response.status_code < 400 else {}
    except (httpx.HTTPError, ValueError):
        return None
    return data.get("email") or data.get("mail") or data.get("userPrincipalName")


def oauth_callback(db: Session, provider: str, code: str, state: str) -> IntegrationConnection:
    meta = provider_meta(provider)
    try:
        claims = decode_token(state, expected_type="oauth_state")
    except TokenError as exc:
        raise IntegrationError(f"Invalid OAuth state: {exc}") from exc
    if claims.get("provider") != provider:
        raise IntegrationError("OAuth state does not match this provider")
    user = db.get(User, int(claims["uid"]))
    if user is None or user.role != "admin":
        raise IntegrationError("Only an administrator can complete an integration connection")
    token = oauth.exchange_code(meta["oauth_provider"], provider, code)
    conn = _connection(db, provider)
    oauth.store_tokens(conn, token)
    conn.status, conn.mode, conn.last_error = "connected", "live", None
    conn.connected_by_id = user.id
    conn.account_email = _fetch_account_email(meta["oauth_provider"], token.get("access_token", ""))
    settings = dict(conn.settings or {})
    settings.pop("needs_reauth", None)
    conn.settings = settings
    log_user_action(db, user, "integration.connected", f"Connected {meta['display_name']} via OAuth 2.0",
                    entity_type="integration")
    db.commit()
    return conn


def disconnect(db: Session, provider: str, user: User) -> None:
    meta = provider_meta(provider)
    conn = _connection(db, provider)
    conn.status = "disconnected"
    conn.access_token_enc = conn.refresh_token_enc = None
    conn.token_expires_at = None
    conn.account_email = None
    log_user_action(db, user, "integration.disconnected", f"Disconnected {meta['display_name']}",
                    entity_type="integration")
    db.commit()


def set_access_mode(db: Session, provider: str, access_mode: str, user: User) -> dict[str, Any]:
    if access_mode not in ("read_only", "read_write"):
        raise IntegrationError("access_mode must be 'read_only' or 'read_write'")
    meta = provider_meta(provider)
    conn = _connection(db, provider)
    conn.access_mode = access_mode
    message = f"{meta['display_name']} set to {access_mode.replace('_', '-')} access"
    if conn.mode == "live" and conn.status == "connected" and access_mode == "read_write":
        settings = dict(conn.settings or {})
        settings["needs_reauth"] = True
        conn.settings = settings
        message += ". Reconnect to grant the additional write permissions."
    elif conn.mode == "mock" and conn.status == "connected":
        conn.scopes = list(meta["read_scopes"]) + (list(meta["write_scopes"]) if access_mode == "read_write" else [])
    log_user_action(db, user, "integration.access_mode", message, entity_type="integration")
    db.commit()
    return {"message": message, "access_mode": access_mode}


def sync(db: Session, provider: str, user: Optional[User] = None, limit: int = 5) -> dict[str, Any]:
    """Pull data from a connected provider. Mail -> emails, Drive -> documents, Calendar -> events."""
    from app.workflows import events

    meta = provider_meta(provider)
    adapter = get_adapter(db, provider)
    conn = adapter.connection
    actor = user.full_name if user else "Scheduler"
    try:
        if isinstance(adapter, MailAdapter):
            created = email_service.ingest_messages(db, provider, adapter.list_messages(limit))
            conn.last_sync_at, conn.last_error = utcnow(), None
            log_event(db, action="integration.synced", message=f"Synced {len(created)} new email(s) from "
                      f"{meta['display_name']}", actor_type="user" if user else "system", actor_name=actor,
                      user_id=user.id if user else None, entity_type="integration")
            if created:
                events.emit(db, "email.received", {"email_ids": [e.id for e in created], "email_count": len(created),
                                                   "provider": provider}, user_id=user.id if user else None)
            db.commit()
            return {"provider": provider, "imported": len(created), "email_ids": [e.id for e in created]}
        if isinstance(adapter, StorageAdapter):
            imported = []
            for remote in adapter.list_files(20):
                if db.scalar(select(Document.id).where(Document.source == provider,
                                                       Document.external_id == remote.external_id)):
                    continue
                name, content = adapter.download_file(remote)
                try:
                    doc = document_service.store_document(db, name, content, uploaded_by=user, source=provider,
                                                          external_id=remote.external_id)
                    imported.append(doc)
                except document_service.DocumentError as exc:
                    log_event(db, action="integration.file_skipped", message=f"Skipped {remote.name}: {exc}",
                              actor_type="system", status="skipped", level="warning", entity_type="integration")
            conn.last_sync_at, conn.last_error = utcnow(), None
            log_event(db, action="integration.synced", message=f"Imported {len(imported)} document(s) from "
                      f"{meta['display_name']}", actor_type="user" if user else "system", actor_name=actor,
                      user_id=user.id if user else None, entity_type="integration")
            if imported:
                events.emit(db, "document.uploaded", {"document_ids": [d.id for d in imported],
                                                      "document_count": len(imported), "source": provider},
                            user_id=user.id if user else None)
            db.commit()
            return {"provider": provider, "imported": len(imported), "document_ids": [d.id for d in imported]}
        if not isinstance(adapter, CalendarAdapter):
            raise IntegrationError(f"{meta['display_name']} cannot be synced")
        events_list = [e.as_dict() for e in adapter.list_events(14)]
        conn.last_sync_at, conn.last_error = utcnow(), None
        db.commit()
        return {"provider": provider, "imported": 0, "events": events_list}
    except IntegrationError as exc:
        conn.last_error = str(exc)[:500]
        db.commit()
        raise


def calendar_events(db: Session, days: int = 14) -> list[dict[str, Any]]:
    adapter = get_typed_adapter(db, "google_calendar", CalendarAdapter)
    return [e.as_dict() for e in adapter.list_events(days)]


def execute_approved_action(db: Session, approval: Approval) -> dict[str, Any]:
    """The only path that modifies external systems. Requires an approved, unexecuted approval."""
    if approval.status != "approved":
        raise PermissionError("External actions can only run after the request is approved")
    if approval.executed:
        return approval.execution_result or {}
    action = approval.action_type
    payload = approval.payload or {}
    if action in ("send_email", "send_email_reply"):
        provider = approval.provider or email_service.default_mail_provider(db)
        if not provider:
            raise IntegrationError("No email integration is connected")
        to = payload.get("to") or []
        if not to:
            raise IntegrationError("The approved email has no recipients")
        result = get_typed_adapter(db, provider, MailAdapter).send_message(to, payload.get("subject", ""), payload.get("body", ""))
        if action == "send_email_reply" and payload.get("email_id"):
            email = db.get(Email, payload["email_id"])
            if email is not None:
                email.status = "replied"
    elif action == "create_calendar_event":
        start = datetime.fromisoformat(payload["start"].rstrip("Z"))
        end = datetime.fromisoformat(payload["end"].rstrip("Z"))
        result = get_typed_adapter(db, approval.provider or "google_calendar", CalendarAdapter).create_event(
            payload.get("title", "Meeting"), start, end, payload.get("description", ""), payload.get("attendees", []))
    elif action == "workflow_gate":
        result = {"message": "Approval gate passed"}
    else:
        raise IntegrationError(f"Unsupported approved action '{action}'")
    approval.executed = True
    approval.execution_status = "succeeded"
    approval.execution_result = result
    log_event(db, action="approval.executed", message=f"Executed approved action \"{approval.title}\"",
              actor_type="system", actor_name="Integration Service", entity_type="approval", entity_id=approval.id,
              details=result)
    return result
