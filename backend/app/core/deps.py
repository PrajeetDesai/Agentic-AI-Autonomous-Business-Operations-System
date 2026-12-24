"""FastAPI dependencies: database sessions, authentication and authorization."""
from __future__ import annotations

from typing import Callable, Iterator

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.permissions import has_permission
from app.core.security import TokenError, decode_token
from app.database.models import User
from app.database.session import SessionLocal

bearer_scheme = HTTPBearer(auto_error=False)


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None or not credentials.credentials:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated",
                            headers={"WWW-Authenticate": "Bearer"})
    try:
        payload = decode_token(credentials.credentials)
        user_id = int(payload["sub"])
    except (TokenError, KeyError, ValueError) as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, str(exc) or "Invalid token",
                            headers={"WWW-Authenticate": "Bearer"}) from exc
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User not found or inactive",
                            headers={"WWW-Authenticate": "Bearer"})
    return user


def require_permissions(*permissions: str) -> Callable[..., User]:
    """Dependency factory: the user must hold every listed permission."""

    def dependency(user: User = Depends(get_current_user)) -> User:
        missing = [p for p in permissions if not has_permission(user.role, p)]
        if missing:
            raise HTTPException(status.HTTP_403_FORBIDDEN,
                                f"Insufficient permissions: requires {', '.join(missing)}")
        return user

    return dependency


def require_any_permission(*permissions: str) -> Callable[..., User]:
    """Dependency factory: the user must hold at least one listed permission."""

    def dependency(user: User = Depends(get_current_user)) -> User:
        if not any(has_permission(user.role, p) for p in permissions):
            raise HTTPException(status.HTTP_403_FORBIDDEN,
                                f"Insufficient permissions: requires one of {', '.join(permissions)}")
        return user

    return dependency
