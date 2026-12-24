"""Authentication endpoints: registration, login, profile and password management."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.deps import get_current_user, get_db
from app.core.security import create_access_token, hash_password, login_throttle, verify_password
from app.database.models import Department, User
from app.database.session import utcnow
from app.schemas.auth import LoginRequest, PasswordChange, ProfileUpdate, RegisterRequest
from app.schemas.serializers import department_out, user_out
from app.services import settings_service
from app.services.log_service import log_event, log_user_action
from app.services.notification_service import notify_roles

router = APIRouter(prefix="/auth", tags=["auth"])
DEMO_LOGIN_EMAILS = ("admin@opspilot.local", "manager@opspilot.local", "employee@opspilot.local")


def _token_response(user: User) -> dict:
    token = create_access_token(user.id, user.role, {"name": user.full_name})
    return {"access_token": token, "token_type": "bearer", "user": user_out(user, include_permissions=True)}


@router.get("/config")
def auth_config(db: Session = Depends(get_db)) -> dict:
    """Public configuration needed by the login page. Demo account emails (never passwords) are listed only
    while demo data seeding is enabled outside production."""
    demo_accounts = []
    if settings.SEED_DEMO_DATA and settings.ENV != "production":
        for email in DEMO_LOGIN_EMAILS:
            user = db.scalar(select(User).where(User.email == email, User.is_active.is_(True)))
            if user is not None:
                demo_accounts.append({"email": user.email, "full_name": user.full_name, "role": user.role})
    return {
        "allow_registration": settings_service.get_setting(db, "auth.allow_registration"),
        "departments": [department_out(d) for d in db.scalars(select(Department).order_by(Department.name))],
        "demo_accounts": demo_accounts,
    }


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, db: Session = Depends(get_db)) -> dict:
    if not settings_service.get_setting(db, "auth.allow_registration"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Self-registration is disabled. Contact an administrator.")
    if db.scalar(select(User.id).where(func.lower(User.email) == payload.email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists")
    if payload.department_id is not None and db.get(Department, payload.department_id) is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Department not found")

    # The very first account becomes the administrator; everyone else starts as an employee.
    is_first_user = db.scalar(select(func.count(User.id))) == 0
    user = User(
        email=payload.email,
        full_name=payload.full_name,
        hashed_password=hash_password(payload.password),
        role="admin" if is_first_user else "employee",
        department_id=payload.department_id,
        job_title=payload.job_title or "",
        last_login_at=utcnow(),
    )
    db.add(user)
    db.flush()
    log_user_action(db, user, "auth.register", f"{user.full_name} registered an account", entity_type="user",
                    entity_id=user.id)
    notify_roles(db, ("admin",), "New user registered", f"{user.full_name} ({user.email}) created an account.",
                 category="system", link="#/settings", exclude_user_id=user.id)
    db.commit()
    db.refresh(user)
    return _token_response(user)


@router.post("/login")
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> dict:
    remaining = login_throttle.is_locked(payload.email)
    if remaining:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                            f"Too many failed attempts. Try again in {remaining} seconds.")
    user = db.scalar(select(User).where(func.lower(User.email) == payload.email))
    if user is None or not verify_password(payload.password, user.hashed_password):
        login_throttle.register_failure(payload.email)
        log_event(db, action="auth.login_failed", message=f"Failed login attempt for {payload.email}",
                  actor_type="system", status="failed", level="warning", commit=True)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password")
    if not user.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This account has been deactivated")
    login_throttle.reset(payload.email)
    user.last_login_at = utcnow()
    log_user_action(db, user, "auth.login", f"{user.full_name} signed in", entity_type="user", entity_id=user.id)
    db.commit()
    return _token_response(user)


@router.get("/me")
def me(user: User = Depends(get_current_user)) -> dict:
    return user_out(user, include_permissions=True)


@router.put("/me")
def update_profile(payload: ProfileUpdate, user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)) -> dict:
    if payload.full_name is not None:
        user.full_name = payload.full_name.strip()
    if payload.job_title is not None:
        user.job_title = payload.job_title.strip()
    log_user_action(db, user, "auth.profile_updated", f"{user.full_name} updated their profile",
                    entity_type="user", entity_id=user.id)
    db.commit()
    db.refresh(user)
    return user_out(user, include_permissions=True)


@router.post("/change-password")
def change_password(payload: PasswordChange, user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)) -> dict:
    if not verify_password(payload.current_password, user.hashed_password):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Current password is incorrect")
    if payload.current_password == payload.new_password:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "New password must differ from the current password")
    user.hashed_password = hash_password(payload.new_password)
    log_user_action(db, user, "auth.password_changed", f"{user.full_name} changed their password",
                    entity_type="user", entity_id=user.id)
    db.commit()
    return {"message": "Password updated successfully"}
