"""Application configuration loaded from environment variables (and an optional .env file).

No credentials are hardcoded: secrets come from the environment. When no
OPSPILOT_SECRET_KEY is provided, a random key is generated once and persisted
under the data directory so issued tokens survive restarts.
"""
from __future__ import annotations

import os
import secrets
from functools import lru_cache
from typing import overload
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[3]
load_dotenv(PROJECT_ROOT / ".env", override=False)


@overload
def _env(name: str) -> str | None: ...
@overload
def _env(name: str, default: str) -> str: ...
@overload
def _env(name: str, default: None) -> str | None: ...
def _env(name: str, default: str | None = None) -> str | None:
    value = os.getenv(name)
    if value is None or value.strip() == "":
        return default
    return value.strip()


def _env_bool(name: str, default: bool) -> bool:
    value = _env(name)
    if value is None:
        return default
    return value.lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    value = _env(name)
    try:
        return int(value) if value is not None else default
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    value = _env(name)
    try:
        return float(value) if value is not None else default
    except ValueError:
        return default


class Settings:
    """Runtime settings. Values are read once at import time."""

    def __init__(self) -> None:
        self.APP_NAME = "AI Business Ops"
        self.APP_TAGLINE = "Agentic AI Autonomous Business Operations System"
        self.VERSION = "1.0.0"
        self.ENV = _env("OPSPILOT_ENV", "development")

        self.DATA_DIR = Path(_env("OPSPILOT_DATA_DIR", str(PROJECT_ROOT / "data")))
        self.DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.UPLOAD_DIR = Path(_env("OPSPILOT_UPLOAD_DIR", str(self.DATA_DIR / "uploads")))
        self.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        self.FRONTEND_DIR = Path(_env("OPSPILOT_FRONTEND_DIR", str(PROJECT_ROOT / "frontend")))

        self.DATABASE_URL = _env("OPSPILOT_DATABASE_URL", f"sqlite:///{(self.DATA_DIR / 'opspilot.db').as_posix()}")

        # Security
        self.SECRET_KEY = _env("OPSPILOT_SECRET_KEY") or self._load_or_create_secret()
        self.JWT_ALGORITHM = "HS256"
        self.ACCESS_TOKEN_EXPIRE_MINUTES = _env_int("OPSPILOT_TOKEN_EXPIRE_MINUTES", 480)
        self.LOGIN_MAX_ATTEMPTS = _env_int("OPSPILOT_LOGIN_MAX_ATTEMPTS", 5)
        self.LOGIN_LOCKOUT_MINUTES = _env_int("OPSPILOT_LOGIN_LOCKOUT_MINUTES", 5)
        self.CORS_ORIGINS = [
            origin.strip()
            for origin in (_env(
                "OPSPILOT_CORS_ORIGINS",
                "http://localhost:5173,http://127.0.0.1:5173,http://localhost:8070,http://127.0.0.1:8070,"
                "http://localhost:5500,http://127.0.0.1:5500",
            ) or "").split(",")
            if origin.strip()
        ]

        # Uploads
        self.MAX_UPLOAD_MB = _env_int("OPSPILOT_MAX_UPLOAD_MB", 10)

        # AI configuration (defaults; admins can change provider/model at runtime in Settings)
        self.AI_PROVIDER = (_env("AI_PROVIDER", "mock") or "mock").lower()
        self.AI_MODEL = _env("AI_MODEL")
        self.AI_TIMEOUT_SECONDS = _env_float("AI_TIMEOUT_SECONDS", 60.0)
        self.AI_FALLBACK_TO_MOCK = _env_bool("AI_FALLBACK_TO_MOCK", True)
        self.AI_MAX_INPUT_CHARS = _env_int("AI_MAX_INPUT_CHARS", 60000)
        self.OPENAI_BASE_URL = _env("OPENAI_BASE_URL", "https://api.openai.com/v1")
        self.OLLAMA_BASE_URL = _env("OLLAMA_BASE_URL", "http://localhost:11434")

        # Background processing
        self.SCHEDULER_ENABLED = _env_bool("OPSPILOT_SCHEDULER_ENABLED", True)
        self.SCHEDULER_INTERVAL_SECONDS = _env_int("OPSPILOT_SCHEDULER_INTERVAL_SECONDS", 30)
        self.WORKFLOW_ASYNC = _env_bool("OPSPILOT_WORKFLOW_ASYNC", True)
        self.WORKFLOW_WORKERS = _env_int("OPSPILOT_WORKFLOW_WORKERS", 4)

        # Demo data
        self.SEED_DEMO_DATA = _env_bool("OPSPILOT_SEED_DEMO_DATA", self.ENV != "production")
        self.DEMO_PASSWORD = _env("OPSPILOT_DEMO_PASSWORD", "OpsPilot@123")

        # OAuth 2.0 for external integrations (all optional)
        self.GOOGLE_CLIENT_ID = _env("GOOGLE_CLIENT_ID")
        self.GOOGLE_CLIENT_SECRET = _env("GOOGLE_CLIENT_SECRET")
        self.MS_CLIENT_ID = _env("MS_CLIENT_ID")
        self.MS_CLIENT_SECRET = _env("MS_CLIENT_SECRET")
        self.MS_TENANT_ID = _env("MS_TENANT_ID", "common")
        self.OAUTH_REDIRECT_BASE = _env("OAUTH_REDIRECT_BASE", "http://localhost:8070")
        # Where the web UI is served (OAuth callbacks return here). Empty = same origin as the API.
        self.FRONTEND_URL = (_env("OPSPILOT_FRONTEND_URL", "") or "").rstrip("/")

    def _load_or_create_secret(self) -> str:
        key_file = self.DATA_DIR / ".secret_key"
        if key_file.exists():
            content = key_file.read_text(encoding="utf-8").strip()
            if content:
                return content
        key = secrets.token_urlsafe(48)
        key_file.write_text(key, encoding="utf-8")
        return key

    @property
    def is_sqlite(self) -> bool:
        return self.DATABASE_URL.startswith("sqlite")

    @property
    def max_upload_bytes(self) -> int:
        return self.MAX_UPLOAD_MB * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
