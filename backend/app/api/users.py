"""User and department management endpoints."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.constants import OPEN_TASK_STATUSES
from app.core.deps import get_current_user, get_db, require_permissions
from app.core.security import hash_password
from app.database.models import Department, Task, User
from app.schemas.auth import DepartmentCreate, DepartmentUpdate, UserCreate, UserUpdate
from app.schemas.serializers import department_out, user_out
from app.services.log_service import log_user_action

router = APIRouter(tags=["users"])


# --------------------------------------------------------------------------- users
@router.get("/users")
def list_users(
    search: Optional[str] = Query(default=None, max_length=100),
    role: Optional[str] = None,
    department_id: Optional[int] = None,
    include_inactive: bool = False,
    _: User = Depends(require_permissions("users:read")),
    db: Session = Depends(get_db),
) -> list[dict]:
    stmt = select(User).order_by(User.full_name)
    if not include_inactive:
        stmt = stmt.where(User.is_active.is_(True))
    if role:
        stmt = stmt.where(User.role == role)
    if department_id:
        stmt = stmt.where(User.department_id == department_id)
    if search:
        like = f"%{search.lower()}%"
        stmt = stmt.where(or_(func.lower(User.full_name).like(like), func.lower(User.email).like(like)))
    users = list(db.scalars(stmt))
    open_counts = dict(db.execute(
        select(Task.assignee_id, func.count(Task.id))
        .where(Task.status.in_(OPEN_TASK_STATUSES), Task.assignee_id.is_not(None))
        .group_by(Task.assignee_id)
    ).all())
    result = []
    for u in users:
        data = user_out(u)
        data["open_tasks"] = open_counts.get(u.id, 0)
        result.append(data)
    return result


@router.get("/users/assignable")
def assignable_users(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> list[dict]:
    """Lightweight list used by task forms (employees only see their department)."""
    stmt = select(User).where(User.is_active.is_(True)).order_by(User.full_name)
    if user.role == "employee":
        stmt = stmt.where(or_(User.department_id == user.department_id, User.id == user.id))
    return [{"id": u.id, "full_name": u.full_name, "role": u.role, "department_id": u.department_id,
             "department": u.department.name if u.department else None} for u in db.scalars(stmt)]


@router.post("/users", status_code=status.HTTP_201_CREATED)
def create_user(payload: UserCreate, admin: User = Depends(require_permissions("users:manage")),
                db: Session = Depends(get_db)) -> dict:
    if db.scalar(select(User.id).where(func.lower(User.email) == payload.email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists")
    if payload.department_id is not None and db.get(Department, payload.department_id) is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Department not found")
    user = User(email=payload.email, full_name=payload.full_name.strip(), role=payload.role,
                hashed_password=hash_password(payload.password), department_id=payload.department_id,
                job_title=payload.job_title or "")
    db.add(user)
    db.flush()
    log_user_action(db, admin, "user.created", f"Created user {user.full_name} ({user.role})",
                    entity_type="user", entity_id=user.id)
    db.commit()
    db.refresh(user)
    return user_out(user)


@router.patch("/users/{user_id}")
def update_user(user_id: int, payload: UserUpdate, admin: User = Depends(require_permissions("users:manage")),
                db: Session = Depends(get_db)) -> dict:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    changes = payload.model_dump(exclude_unset=True)
    if user.id == admin.id and (changes.get("role", "admin") != "admin" or changes.get("is_active") is False):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "You cannot demote or deactivate your own account")
    if "department_id" in changes and changes["department_id"] is not None \
            and db.get(Department, changes["department_id"]) is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Department not found")
    if changes.get("role") and changes["role"] != "admin" and user.role == "admin":
        admins = db.scalar(select(func.count(User.id)).where(User.role == "admin", User.is_active.is_(True))) or 0
        if admins <= 1:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "At least one active administrator is required")
    password = changes.pop("password", None)
    for field, value in changes.items():
        setattr(user, field, value.strip() if isinstance(value, str) else value)
    if password:
        user.hashed_password = hash_password(password)
    log_user_action(db, admin, "user.updated", f"Updated user {user.full_name}", entity_type="user",
                    entity_id=user.id, details={k: v for k, v in changes.items()})
    db.commit()
    db.refresh(user)
    return user_out(user)


@router.delete("/users/{user_id}")
def deactivate_user(user_id: int, admin: User = Depends(require_permissions("users:manage")),
                    db: Session = Depends(get_db)) -> dict:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    if user.id == admin.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "You cannot deactivate your own account")
    user.is_active = False
    log_user_action(db, admin, "user.deactivated", f"Deactivated user {user.full_name}", entity_type="user",
                    entity_id=user.id)
    db.commit()
    return {"message": f"{user.full_name} has been deactivated"}


# --------------------------------------------------------------------------- departments
@router.get("/departments")
def list_departments(_: User = Depends(get_current_user), db: Session = Depends(get_db)) -> list[dict]:
    departments = list(db.scalars(select(Department).order_by(Department.name)))
    members = dict(db.execute(select(User.department_id, func.count(User.id))
                              .where(User.is_active.is_(True)).group_by(User.department_id)).all())
    open_tasks = dict(db.execute(select(Task.department_id, func.count(Task.id))
                                 .where(Task.status.in_(OPEN_TASK_STATUSES)).group_by(Task.department_id)).all())
    result = []
    for d in departments:
        data = department_out(d)
        data["member_count"] = members.get(d.id, 0)
        data["open_tasks"] = open_tasks.get(d.id, 0)
        result.append(data)
    return result


@router.post("/departments", status_code=status.HTTP_201_CREATED)
def create_department(payload: DepartmentCreate, admin: User = Depends(require_permissions("departments:manage")),
                      db: Session = Depends(get_db)) -> dict:
    if db.scalar(select(Department.id).where(func.lower(Department.name) == payload.name.lower())):
        raise HTTPException(status.HTTP_409_CONFLICT, "A department with this name already exists")
    dept = Department(name=payload.name, description=payload.description or "")
    db.add(dept)
    db.flush()
    log_user_action(db, admin, "department.created", f"Created department {dept.name}",
                    entity_type="department", entity_id=dept.id)
    db.commit()
    return department_out(dept)


@router.patch("/departments/{department_id}")
def update_department(department_id: int, payload: DepartmentUpdate,
                      admin: User = Depends(require_permissions("departments:manage")),
                      db: Session = Depends(get_db)) -> dict:
    dept = db.get(Department, department_id)
    if dept is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Department not found")
    if payload.name and payload.name.strip().lower() != dept.name.lower():
        if db.scalar(select(Department.id).where(func.lower(Department.name) == payload.name.strip().lower())):
            raise HTTPException(status.HTTP_409_CONFLICT, "A department with this name already exists")
        dept.name = payload.name.strip()
    if payload.description is not None:
        dept.description = payload.description
    log_user_action(db, admin, "department.updated", f"Updated department {dept.name}",
                    entity_type="department", entity_id=dept.id)
    db.commit()
    return department_out(dept)


@router.delete("/departments/{department_id}")
def delete_department(department_id: int, admin: User = Depends(require_permissions("departments:manage")),
                      db: Session = Depends(get_db)) -> dict:
    dept = db.get(Department, department_id)
    if dept is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Department not found")
    open_tasks = db.scalar(select(func.count(Task.id)).where(Task.department_id == dept.id,
                                                             Task.status.in_(OPEN_TASK_STATUSES)))
    if open_tasks:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            f"Department has {open_tasks} open task(s); reassign them before deleting")
    name = dept.name
    db.delete(dept)
    log_user_action(db, admin, "department.deleted", f"Deleted department {name}", entity_type="department",
                    entity_id=department_id)
    db.commit()
    return {"message": f"Department {name} deleted"}
