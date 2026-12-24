"""Approval Center logic: creation, authenticated decisions, tamper-evident records and execution."""
from __future__ import annotations

from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import sign_record, verify_record
from app.database.models import Approval, User
from app.database.session import utcnow
from app.schemas.common import iso
from app.services.log_service import log_event, log_user_action
from app.services.notification_service import notify_roles, notify_user


class ApprovalError(ValueError):
    pass


def create_approval(db: Session, *, title: str, description: str, action_type: str, payload: dict[str, Any],
                    risk_level: str = "medium", requested_by: str = "System",
                    requested_by_user_id: Optional[int] = None, workflow_run_id: Optional[int] = None,
                    step_index: Optional[int] = None, provider: Optional[str] = None,
                    entity_type: Optional[str] = None, entity_id: Optional[int] = None) -> Approval:
    approval = Approval(title=title[:255], description=description, action_type=action_type, payload=payload,
                        risk_level=risk_level, requested_by=requested_by, requested_by_user_id=requested_by_user_id,
                        workflow_run_id=workflow_run_id, step_index=step_index, provider=provider,
                        entity_type=entity_type, entity_id=entity_id, status="pending")
    db.add(approval)
    db.flush()
    notify_roles(db, ("admin", "manager"), "Approval required", f"{title} (requested by {requested_by})",
                 type="warning", category="approval", link=f"#/approvals?approval={approval.id}",
                 exclude_user_id=requested_by_user_id)
    log_event(db, action="approval.requested", message=f"Approval requested: {title}", actor_type="system",
              actor_name=requested_by, entity_type="approval", entity_id=approval.id,
              workflow_run_id=workflow_run_id, details={"action_type": action_type, "risk_level": risk_level})
    return approval


def find_for_step(db: Session, run_id: int, step_index: int) -> Optional[Approval]:
    return db.scalar(select(Approval).where(Approval.workflow_run_id == run_id, Approval.step_index == step_index)
                     .order_by(Approval.id.desc()).limit(1))


def record_payload(approval: Approval) -> dict[str, Any]:
    """Canonical fields covered by the approval signature."""
    return {
        "id": approval.id,
        "action_type": approval.action_type,
        "payload": approval.payload,
        "status": approval.status,
        "requested_by": approval.requested_by,
        "workflow_run_id": approval.workflow_run_id,
        "decided_by_id": approval.decided_by_id,
        "decided_at": iso(approval.decided_at),
        "decision_note": approval.decision_note or "",
        "created_at": iso(approval.created_at),
    }


def verify(approval: Approval) -> bool:
    return verify_record(record_payload(approval), approval.record_hash)


def decide(db: Session, approval: Approval, user: User, decision: str, note: Optional[str] = None) -> Approval:
    if decision not in ("approved", "rejected"):
        raise ApprovalError("Decision must be 'approved' or 'rejected'")
    if approval.status != "pending":
        raise ApprovalError(f"This request has already been {approval.status}")
    if approval.requested_by_user_id == user.id and user.role != "admin":
        raise ApprovalError("You cannot decide on your own request; another approver is required")
    approval.status = decision
    approval.decided_by_id = user.id
    approval.decided_at = utcnow()
    approval.decision_note = (note or "").strip()[:1000] or None
    approval.record_hash = sign_record(record_payload(approval))
    log_user_action(db, user, f"approval.{decision}", f"{user.full_name} {decision} \"{approval.title}\"",
                    entity_type="approval", entity_id=approval.id,
                    details={"note": approval.decision_note, "record_hash": approval.record_hash})
    if approval.requested_by_user_id and approval.requested_by_user_id != user.id:
        notify_user(db, approval.requested_by_user_id, f"Request {decision}",
                    f"\"{approval.title}\" was {decision} by {user.full_name}.",
                    type="success" if decision == "approved" else "warning", category="approval",
                    link=f"#/approvals?approval={approval.id}")
    db.commit()

    if approval.workflow_run_id:
        from app.workflows import engine

        engine.resume_after_approval(db, approval)
    elif decision == "approved":
        execute(db, approval)
    return approval


def execute(db: Session, approval: Approval) -> dict[str, Any]:
    """Execute a standalone approved action. Failures are recorded on the approval, not raised."""
    from app.services import integration_service

    try:
        result = integration_service.execute_approved_action(db, approval)
    except Exception as exc:  # recorded for the approver to see
        db.rollback()
        approval = db.get_one(Approval, approval.id)
        approval.execution_status = "failed"
        approval.execution_result = {"error": str(exc)}
        log_event(db, action="approval.execution_failed", message=f"Execution of \"{approval.title}\" failed: {exc}",
                  actor_type="system", status="failed", level="error", entity_type="approval", entity_id=approval.id)
        db.commit()
        return {"error": str(exc)}
    db.commit()
    return result


def cancel_for_run(db: Session, run_id: int, reason: str) -> int:
    count = 0
    for approval in db.scalars(select(Approval).where(Approval.workflow_run_id == run_id, Approval.status == "pending")):
        approval.status = "cancelled"
        approval.decision_note = reason
        approval.decided_at = utcnow()
        approval.record_hash = sign_record(record_payload(approval))
        count += 1
    return count
