"""Password hashing, JWT handling, record signing and secret encryption."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
import jwt
from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings


# --------------------------------------------------------------------------- passwords
def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=12)).decode("utf-8")


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), hashed.encode("utf-8"))
    except (ValueError, TypeError):
        return False


# --------------------------------------------------------------------------- JWT
class TokenError(Exception):
    pass


def create_access_token(subject: str | int, role: str, extra: dict[str, Any] | None = None,
                        expires_minutes: int | None = None) -> str:
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "sub": str(subject),
        "role": role,
        "type": "access",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=expires_minutes or settings.ACCESS_TOKEN_EXPIRE_MINUTES)).timestamp()),
    }
    if extra:
        payload.update(extra)
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def create_signed_token(payload: dict[str, Any], token_type: str, expires_minutes: int = 15) -> str:
    """Short-lived signed token, e.g. OAuth 'state' parameters."""
    now = datetime.now(timezone.utc)
    body = {**payload, "type": token_type, "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=expires_minutes)).timestamp())}
    return jwt.encode(body, settings.SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def decode_token(token: str, expected_type: str = "access") -> dict[str, Any]:
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])
    except jwt.ExpiredSignatureError as exc:
        raise TokenError("Token has expired") from exc
    except jwt.PyJWTError as exc:
        raise TokenError("Invalid token") from exc
    if payload.get("type") != expected_type:
        raise TokenError("Invalid token type")
    return payload


# --------------------------------------------------------------------------- record signing
def sign_record(data: dict[str, Any]) -> str:
    """HMAC-SHA256 signature over a canonical JSON representation (tamper evidence)."""
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"), default=str)
    return hmac.new(settings.SECRET_KEY.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256).hexdigest()


def verify_record(data: dict[str, Any], signature: str | None) -> bool:
    if not signature:
        return False
    return hmac.compare_digest(sign_record(data), signature)


# --------------------------------------------------------------------------- secret encryption
def _fernet() -> Fernet:
    digest = hashlib.sha256(("opspilot-token-encryption:" + settings.SECRET_KEY).encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret(value: str | None) -> str | None:
    if not value:
        return None
    return _fernet().encrypt(value.encode("utf-8")).decode("utf-8")


def decrypt_secret(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return _fernet().decrypt(value.encode("utf-8")).decode("utf-8")
    except InvalidToken:
        return None


# --------------------------------------------------------------------------- login throttling
class LoginThrottle:
    """In-memory brute-force protection keyed by e-mail address."""

    def __init__(self, max_attempts: int, lockout_minutes: int) -> None:
        self.max_attempts = max_attempts
        self.lockout_seconds = lockout_minutes * 60
        self._failures: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def _recent(self, key: str) -> list[float]:
        cutoff = time.time() - self.lockout_seconds
        attempts = [t for t in self._failures.get(key, []) if t >= cutoff]
        self._failures[key] = attempts
        return attempts

    def is_locked(self, key: str) -> int:
        """Return remaining lockout seconds (0 when not locked)."""
        with self._lock:
            attempts = self._recent(key)
            if len(attempts) >= self.max_attempts:
                return max(1, int(attempts[0] + self.lockout_seconds - time.time()))
            return 0

    def register_failure(self, key: str) -> None:
        with self._lock:
            self._recent(key).append(time.time())

    def reset(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)


login_throttle = LoginThrottle(settings.LOGIN_MAX_ATTEMPTS, settings.LOGIN_LOCKOUT_MINUTES)
