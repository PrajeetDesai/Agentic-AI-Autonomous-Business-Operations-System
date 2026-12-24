"""Runtime application settings persisted in the database (with typed defaults)."""
from __future__ import annotations

import threading
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings as env_settings
from app.database.models import AppSetting

AI_PROVIDERS = ("mock", "anthropic", "openai", "ollama")

DEFAULT_MODELS = {
    "mock": "opspilot-heuristic-v1",
    "anthropic": "claude-opus-5-5",
    "openai": "gpt-4o-mini",
    "ollama": "llama3.1",
}

# key -> (default, type, description)
SETTING_DEFINITIONS: dict[str, tuple[Any, type, str]] = {
    "ai.provider": (env_settings.AI_PROVIDER if env_settings.AI_PROVIDER in AI_PROVIDERS else "mock", str,
                    "AI provider used by agents (mock runs fully offline)"),
    "ai.model": (env_settings.AI_MODEL or "", str, "Model name; empty uses the provider default"),
    "ai.fallback_to_mock": (env_settings.AI_FALLBACK_TO_MOCK, bool,
                            "Fall back to the built-in heuristic engine when the LLM call fails"),
    "auth.allow_registration": (True, bool, "Allow public self-registration (new users get the Employee role)"),
    "automation.auto_process_emails": (True, bool, "Trigger email workflows automatically when emails arrive"),
    "automation.auto_process_documents": (True, bool, "Trigger document workflows automatically on upload"),
    "automation.autopilot_enabled": (False, bool, "Let the Manager Agent run a full operations cycle on a schedule"),
    "automation.autopilot_interval_minutes": (30, int, "Minutes between autopilot cycles"),
    "monitoring.interval_minutes": (10, int, "Minutes between Monitoring Agent health checks"),
    "monitoring.stale_email_hours": (4, int, "Unprocessed emails older than this raise an alert"),
    "monitoring.stale_approval_hours": (24, int, "Pending approvals older than this raise an alert"),
    "tasks.duplicate_threshold": (0.82, float, "Similarity (0-1) above which tasks are treated as duplicates"),
    "tasks.escalation_grace_hours": (0, int, "Hours past due before an overdue task is escalated"),
    "tasks.reminder_hours": (24, int, "Send deadline reminders this many hours before a task is due"),
    "notifications.deadline_reminders": (True, bool, "Send scheduled deadline reminder notifications"),
}

PUBLIC_KEYS = {"auth.allow_registration"}

_cache: dict[str, Any] = {}
_cache_lock = threading.Lock()


def _coerce(key: str, value: Any) -> Any:
    default, typ, _ = SETTING_DEFINITIONS[key]
    if value is None:
        return default
    try:
        if typ is bool:
            if isinstance(value, str):
                return value.strip().lower() in {"1", "true", "yes", "on"}
            return bool(value)
        if typ is int:
            return int(value)
        if typ is float:
            return float(value)
        return str(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid value for {key}: {value!r}") from exc


def get_setting(db: Session, key: str) -> Any:
    if key not in SETTING_DEFINITIONS:
        raise KeyError(key)
    with _cache_lock:
        if key in _cache:
            return _cache[key]
    row = db.get(AppSetting, key)
    value = _coerce(key, row.value) if row is not None else SETTING_DEFINITIONS[key][0]
    with _cache_lock:
        _cache[key] = value
    return value


def get_all_settings(db: Session) -> dict[str, Any]:
    rows = {row.key: row.value for row in db.scalars(select(AppSetting))}
    result = {}
    for key, (default, typ, description) in SETTING_DEFINITIONS.items():
        value = _coerce(key, rows[key]) if key in rows else default
        result[key] = {"value": value, "default": default, "type": typ.__name__, "description": description}
    return result


def validate_setting(key: str, value: Any) -> Any:
    if key not in SETTING_DEFINITIONS:
        raise ValueError(f"Unknown setting: {key}")
    value = _coerce(key, value)
    if key == "ai.provider" and value not in AI_PROVIDERS:
        raise ValueError(f"ai.provider must be one of {', '.join(AI_PROVIDERS)}")
    if key == "tasks.duplicate_threshold" and not 0.5 <= float(value) <= 1.0:
        raise ValueError("tasks.duplicate_threshold must be between 0.5 and 1.0")
    if key.endswith("_minutes") and float(value) < 1:
        raise ValueError(f"{key} must be at least 1")
    if key.endswith("_hours") and float(value) < 0:
        raise ValueError(f"{key} cannot be negative")
    if key == "ai.model" and len(value) > 120:
        raise ValueError("ai.model is too long")
    return value


def update_settings(db: Session, updates: dict[str, Any], user_id: int | None = None) -> dict[str, Any]:
    validated = {key: validate_setting(key, value) for key, value in updates.items()}
    for key, value in validated.items():
        row = db.get(AppSetting, key)
        if row is None:
            db.add(AppSetting(key=key, value=value, updated_by_id=user_id))
        else:
            row.value = value
            row.updated_by_id = user_id
    db.commit()
    invalidate_cache()
    return validated


def set_internal(db: Session, key: str, value: Any) -> None:
    """Store internal state (not user-facing settings), e.g. last monitoring result."""
    row = db.get(AppSetting, key)
    if row is None:
        db.add(AppSetting(key=key, value=value))
    else:
        row.value = value


def get_internal(db: Session, key: str, default: Any = None) -> Any:
    row = db.get(AppSetting, key)
    return row.value if row is not None else default


def invalidate_cache() -> None:
    with _cache_lock:
        _cache.clear()


def effective_ai_model(db: Session) -> str:
    provider = get_setting(db, "ai.provider")
    model = get_setting(db, "ai.model")
    return model or DEFAULT_MODELS.get(provider, "")
