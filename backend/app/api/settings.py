"""System settings, system information and external integration (OAuth 2.0) endpoints."""
from __future__ import annotations

import platform
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents.llm import provider_catalog
from app.core.config import settings as env
from app.core.deps import get_db, require_any_permission, require_permissions
from app.database.models import Department, Document, Email, Task, User, Workflow
from app.integrations.base import IntegrationError
from app.integrations.registry import connected_providers, get_connection, provider_meta, public_meta
from app.schemas.requests import IntegrationAccessMode, IntegrationConnect, SettingsUpdate
from app.schemas.serializers import integration_out
from app.services import integration_service, settings_service
from app.services.log_service import log_user_action
from app.services.scheduler import scheduler

router = APIRouter(tags=["settings"])


# --------------------------------------------------------------------------- settings
@router.get("/settings")
def get_settings(_: User = Depends(require_permissions("settings:read")), db: Session = Depends(get_db)) -> dict:
    return {"settings": settings_service.get_all_settings(db), "ai_providers": provider_catalog(),
            "default_models": settings_service.DEFAULT_MODELS}


@router.put("/settings")
def update_settings(payload: SettingsUpdate, user: User = Depends(require_permissions("settings:manage")),
                    db: Session = Depends(get_db)) -> dict:
    try:
        changed = settings_service.update_settings(db, payload.values, user.id)
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    log_user_action(db, user, "settings.updated", f"Updated settings: {', '.join(sorted(changed))}",
                    details={"values": changed}, commit=True)
    return {"message": "Settings saved", "settings": settings_service.get_all_settings(db)}


@router.get("/settings/system-info")
def system_info(_: User = Depends(require_permissions("settings:read")), db: Session = Depends(get_db)) -> dict:
    def count(model) -> int:
        return db.scalar(select(func.count(model.id))) or 0

    return {
        "app": env.APP_NAME, "version": env.VERSION, "environment": env.ENV,
        "python": platform.python_version(),
        "database": "SQLite" if env.DATABASE_URL.startswith("sqlite") else env.DATABASE_URL.split(":", 1)[0],
        "ai_provider": settings_service.get_setting(db, "ai.provider"),
        "ai_model": settings_service.effective_ai_model(db),
        "max_upload_mb": env.MAX_UPLOAD_MB,
        "token_expiry_minutes": env.ACCESS_TOKEN_EXPIRE_MINUTES,
        "workflow_execution": "background threads" if env.WORKFLOW_ASYNC else "synchronous",
        "scheduler": scheduler.status(),
        "counts": {"users": count(User), "departments": count(Department), "tasks": count(Task),
                   "emails": count(Email), "documents": count(Document), "workflows": count(Workflow)},
        "connected_integrations": connected_providers(db),
    }


@router.post("/settings/scheduler/run")
def run_scheduler_now(user: User = Depends(require_permissions("settings:manage"))) -> dict:
    summary = scheduler.tick()
    return {"message": "Scheduler pass completed", "summary": summary, "scheduler": scheduler.status(),
            "triggered_by": user.full_name}


# --------------------------------------------------------------------------- integrations
def _integration_error(exc: Exception) -> HTTPException:
    return HTTPException(status.HTTP_400_BAD_REQUEST, str(exc))


def _out(db: Session, provider: str) -> dict:
    return integration_out(get_connection(db, provider), provider, public_meta(provider))


@router.get("/integrations")
def list_integrations(_: User = Depends(require_any_permission("settings:read", "integrations:manage")),
                      db: Session = Depends(get_db)) -> list[dict]:
    return integration_service.list_integrations(db)


@router.get("/integrations/google_calendar/events")
def calendar_events(days: int = Query(default=14, ge=1, le=60),
                    _: User = Depends(require_any_permission("emails:reply", "settings:read")),
                    db: Session = Depends(get_db)) -> dict:
    if "google_calendar" not in connected_providers(db, "calendar"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Google Calendar is not connected")
    try:
        return {"events": integration_service.calendar_events(db, days)}
    except IntegrationError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc


@router.post("/integrations/{provider}/connect")
def connect(provider: str, payload: IntegrationConnect, user: User = Depends(require_permissions("integrations:manage")),
            db: Session = Depends(get_db)) -> dict:
    try:
        result = integration_service.connect(db, provider, payload.mode, user)
    except IntegrationError as exc:
        raise _integration_error(exc) from exc
    return {**result, "integration": _out(db, provider)}


@router.get("/integrations/{provider}/callback", include_in_schema=False)
def oauth_callback(provider: str, code: str = "", state: str = "", error: str = "",
                   db: Session = Depends(get_db)) -> RedirectResponse:
    """OAuth 2.0 redirect target. Authenticated through the signed, short-lived state token."""
    target = f"{env.FRONTEND_URL}/app.html#/settings?tab=integrations"
    if error or not code or not state:
        message = error or "Authorization was cancelled"
        return RedirectResponse(f"{target}&integration={quote(provider)}&status=error&message={quote(message)}")
    try:
        provider_meta(provider)
        integration_service.oauth_callback(db, provider, code, state)
    except IntegrationError as exc:
        return RedirectResponse(f"{target}&integration={quote(provider)}&status=error&message={quote(str(exc))}")
    return RedirectResponse(f"{target}&integration={quote(provider)}&status=connected")


@router.post("/integrations/{provider}/disconnect")
def disconnect(provider: str, user: User = Depends(require_permissions("integrations:manage")),
               db: Session = Depends(get_db)) -> dict:
    try:
        integration_service.disconnect(db, provider, user)
    except IntegrationError as exc:
        raise _integration_error(exc) from exc
    return {"message": "Disconnected", "integration": _out(db, provider)}


@router.patch("/integrations/{provider}")
def set_access_mode(provider: str, payload: IntegrationAccessMode,
                    user: User = Depends(require_permissions("integrations:manage")), db: Session = Depends(get_db)) -> dict:
    try:
        result = integration_service.set_access_mode(db, provider, payload.access_mode, user)
    except IntegrationError as exc:
        raise _integration_error(exc) from exc
    return {**result, "integration": _out(db, provider)}


@router.post("/integrations/{provider}/sync")
def sync(provider: str, user: User = Depends(require_any_permission("integrations:manage", "emails:process")),
         db: Session = Depends(get_db)) -> dict:
    try:
        meta = provider_meta(provider)
        if provider not in connected_providers(db):
            raise IntegrationError(f"{meta['display_name']} is not connected")
        result = integration_service.sync(db, provider, user)
    except IntegrationError as exc:
        raise _integration_error(exc) from exc
    noun = {"mail": "email(s)", "storage": "document(s)", "calendar": "event(s)"}[meta["category"]]
    count = result["imported"] if meta["category"] != "calendar" else len(result.get("events", []))
    return {**result, "message": f"Synced {count} {noun} from {meta['display_name']}",
            "integration": _out(db, provider)}
