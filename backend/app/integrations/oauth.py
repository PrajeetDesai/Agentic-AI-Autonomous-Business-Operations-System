"""OAuth 2.0 (authorization code flow) for Google and Microsoft identity platforms."""
from __future__ import annotations

from datetime import timedelta
from typing import Any, Optional
from urllib.parse import urlencode

import httpx
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import decrypt_secret, encrypt_secret
from app.database.models import IntegrationConnection
from app.database.session import utcnow
from app.integrations.base import IntegrationError


def _config(oauth_provider: str) -> dict[str, Optional[str]]:
    if oauth_provider == "google":
        return {"auth_url": "https://accounts.google.com/o/oauth2/v2/auth",
                "token_url": "https://oauth2.googleapis.com/token",
                "client_id": settings.GOOGLE_CLIENT_ID, "client_secret": settings.GOOGLE_CLIENT_SECRET}
    if oauth_provider == "microsoft":
        tenant = settings.MS_TENANT_ID
        return {"auth_url": f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/authorize",
                "token_url": f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token",
                "client_id": settings.MS_CLIENT_ID, "client_secret": settings.MS_CLIENT_SECRET}
    raise IntegrationError(f"Unknown OAuth provider '{oauth_provider}'")


def is_configured(oauth_provider: str) -> bool:
    cfg = _config(oauth_provider)
    return bool(cfg["client_id"] and cfg["client_secret"])


def redirect_uri(provider: str) -> str:
    return f"{settings.OAUTH_REDIRECT_BASE.rstrip('/')}/api/integrations/{provider}/callback"


def authorization_url(oauth_provider: str, provider: str, scopes: list[str], state: str) -> str:
    cfg = _config(oauth_provider)
    if not is_configured(oauth_provider):
        raise IntegrationError(f"OAuth client credentials for {oauth_provider} are not configured")
    params: dict[str, Any] = {
        "client_id": cfg["client_id"],
        "redirect_uri": redirect_uri(provider),
        "response_type": "code",
        "scope": " ".join(scopes),
        "state": state,
    }
    if oauth_provider == "google":
        params.update({"access_type": "offline", "prompt": "consent", "include_granted_scopes": "true"})
    else:
        params.update({"response_mode": "query", "prompt": "select_account"})
    return f"{cfg['auth_url']}?{urlencode(params)}"


def _token_request(oauth_provider: str, data: dict[str, str]) -> dict[str, Any]:
    cfg = _config(oauth_provider)
    payload = {"client_id": cfg["client_id"], "client_secret": cfg["client_secret"], **data}
    try:
        response = httpx.post(str(cfg["token_url"]), data=payload, timeout=20)
    except httpx.HTTPError as exc:
        raise IntegrationError(f"Could not reach the {oauth_provider} token endpoint: {exc}") from exc
    if response.status_code >= 400:
        raise IntegrationError(f"Token request failed ({response.status_code}): {response.text[:200]}")
    return response.json()


def exchange_code(oauth_provider: str, provider: str, code: str) -> dict[str, Any]:
    return _token_request(oauth_provider, {"grant_type": "authorization_code", "code": code,
                                           "redirect_uri": redirect_uri(provider)})


def store_tokens(conn: IntegrationConnection, token: dict[str, Any]) -> None:
    conn.access_token_enc = encrypt_secret(token.get("access_token"))
    if token.get("refresh_token"):
        conn.refresh_token_enc = encrypt_secret(token["refresh_token"])
    expires_in = int(token.get("expires_in", 3600))
    conn.token_expires_at = utcnow() + timedelta(seconds=max(60, expires_in - 30))
    if token.get("scope"):
        conn.scopes = token["scope"].split(" ")


def get_access_token(db: Session, conn: IntegrationConnection, oauth_provider: str) -> str:
    """Return a valid access token, refreshing it when it is about to expire."""
    token = decrypt_secret(conn.access_token_enc)
    if token and conn.token_expires_at and conn.token_expires_at > utcnow() + timedelta(seconds=60):
        return token
    refresh = decrypt_secret(conn.refresh_token_enc)
    if not refresh:
        raise IntegrationError(f"The {conn.provider} session expired; reconnect the integration")
    data = {"grant_type": "refresh_token", "refresh_token": refresh}
    if oauth_provider == "microsoft" and conn.scopes:
        data["scope"] = " ".join(conn.scopes)
    store_tokens(conn, _token_request(oauth_provider, data))
    db.flush()
    return decrypt_secret(conn.access_token_enc) or ""
