"""Approval Center endpoints: pending requests, signed decisions, history and record verification."""
from __future__ import annotations

from collections import Counter
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.helpers import get_or_404, paginate, split_csv
from app.core.deps import get_db, require_permissions
from app.database.models import Approval, User
from app.database.session import utcnow
from app.schemas.requests import DecisionRequest
from app.schemas.serializers import approval_out
from app.services import approval_service

router = APIRouter(prefix="/approvals", tags=["approvals"])


def _scope(stmt, user: User):
    """Employees only see the requests they raised."""
    if user.role == "employee":
        stmt = stmt.where(Approval.requested_by_user_id == user.id)
    return stmt


def _get(db: Session, approval_id: int, user: User) -> Approval:
    approval = get_or_404(db, Approval, approval_id, "Approval request")
    if user.role == "employee" and approval.requested_by_user_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have access to this approval request")
    return approval


@router.get("")
def list_approvals(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    action_type: Optional[str] = None,
    risk_level: Optional[str] = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    user: User = Depends(require_permissions("approvals:read")),
    db: Session = Depends(get_db),
) -> dict:
    stmt = _scope(select(Approval), user)
    if status_filter:
        stmt = stmt.where(Approval.status.in_(split_csv(status_filter)))
    if action_type:
        stmt = stmt.where(Approval.action_type.in_(split_csv(action_type)))
    if risk_level:
        stmt = stmt.where(Approval.risk_level.in_(split_csv(risk_level)))
    order = (Approval.created_at.desc(), Approval.id.desc())
    rows, total = paginate(db, stmt, page, page_size, order)
    return {"items": [approval_out(a) for a in rows], "total": total, "page": page, "page_size": page_size}


@router.get("/stats")
def approval_stats(user: User = Depends(require_permissions("approvals:read")), db: Session = Depends(get_db)) -> dict:
    approvals = list(db.scalars(_scope(select(Approval), user)))
    counts = Counter(a.status for a in approvals)
    decided = [a for a in approvals if a.decided_at]
    hours = [(a.decided_at - a.created_at).total_seconds() / 3600 for a in decided if a.decided_at]
    now = utcnow()
    pending = [a for a in approvals if a.status == "pending"]
    return {
        "pending": counts["pending"], "approved": counts["approved"], "rejected": counts["rejected"],
        "cancelled": counts["cancelled"], "total": len(approvals),
        "high_risk_pending": sum(1 for a in pending if a.risk_level == "high"),
        "oldest_pending_hours": round(max(((now - a.created_at).total_seconds() / 3600 for a in pending),
                                          default=0), 1),
        "avg_decision_hours": round(sum(hours) / len(hours), 1) if hours else None,
        "execution_failed": sum(1 for a in approvals if a.execution_status == "failed"),
        "can_decide": user.role in ("admin", "manager"),
    }


@router.get("/{approval_id}")
def get_approval(approval_id: int, user: User = Depends(require_permissions("approvals:read")),
                 db: Session = Depends(get_db)) -> dict:
    approval = _get(db, approval_id, user)
    data = approval_out(approval)
    data["signature_valid"] = approval_service.verify(approval) if approval.record_hash else None
    return data


def _decide(db: Session, approval_id: int, user: User, decision: str, note: Optional[str]) -> dict:
    approval = _get(db, approval_id, user)
    try:
        approval = approval_service.decide(db, approval, user, decision, note)
    except approval_service.ApprovalError as exc:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    db.expire_all()
    approval = db.get_one(Approval, approval_id)
    data = approval_out(approval)
    data["signature_valid"] = approval_service.verify(approval)
    if decision == "approved":
        if approval.workflow_run_id:
            data["message"] = "Approved. The workflow run has resumed."
        elif approval.execution_status == "failed":
            data["message"] = f"Approved, but execution failed: {approval.execution_result.get('error')}"
        else:
            data["message"] = "Approved and executed."
    else:
        data["message"] = "Request rejected."
    return data


@router.post("/{approval_id}/approve")
def approve(approval_id: int, payload: DecisionRequest, user: User = Depends(require_permissions("approvals:decide")),
            db: Session = Depends(get_db)) -> dict:
    return _decide(db, approval_id, user, "approved", payload.note)


@router.post("/{approval_id}/reject")
def reject(approval_id: int, payload: DecisionRequest, user: User = Depends(require_permissions("approvals:decide")),
           db: Session = Depends(get_db)) -> dict:
    return _decide(db, approval_id, user, "rejected", payload.note)


@router.get("/{approval_id}/verify")
def verify_approval(approval_id: int, user: User = Depends(require_permissions("approvals:read")),
                    db: Session = Depends(get_db)) -> dict:
    approval = _get(db, approval_id, user)
    if not approval.record_hash:
        return {"id": approval.id, "signed": False, "valid": None,
                "message": "This request has not been decided yet, so it has no signed record."}
    valid = approval_service.verify(approval)
    return {"id": approval.id, "signed": True, "valid": valid, "record_hash": approval.record_hash,
            "message": "The decision record is authentic and unmodified." if valid
            else "Signature mismatch: the decision record was modified after signing."}
