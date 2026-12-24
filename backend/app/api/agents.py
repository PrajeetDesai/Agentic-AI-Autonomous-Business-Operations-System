"""AI Agent Control Center endpoints: status, assigned work, history, run/enable/pause and AI provider checks."""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.llm import AIService, LLMError, provider_catalog
from app.agents.prompts import CONNECTION_TEST_SYSTEM
from app.agents.registry import all_agents, get_agent
from app.api.helpers import paginate, run_agent
from app.core.deps import get_db, require_permissions
from app.database.models import Agent, ExecutionLog, User
from app.schemas.ai import ConnectionTest
from app.schemas.requests import AgentRunRequest, OrchestrateRequest
from app.schemas.serializers import agent_out, log_out
from app.services import settings_service
from app.services.log_service import log_user_action

router = APIRouter(prefix="/agents", tags=["agents"])

# Default "Run now" payloads and the payload keys a user may override for each agent.
DEFAULT_PAYLOADS: dict[str, dict[str, Any]] = {
    "manager": {"goal": "full_cycle"},
    "email": {},
    "document": {},
    "task": {"action": "create_from_pending", "auto_assign": True},
    "priority": {},
    "workflow": {"action": "process_due", "include_fresh": True},
    "reporting": {"report_type": "daily"},
    "monitoring": {},
}
ALLOWED_KEYS: dict[str, set[str]] = {
    "manager": {"goal", "include_report", "report_type"},
    "email": {"email_ids", "force", "limit"},
    "document": {"document_ids", "force", "limit"},
    "task": {"action", "email_ids", "document_ids", "task_ids", "auto_assign"},
    "priority": set(),
    "workflow": {"include_fresh"},
    "reporting": {"report_type"},
    "monitoring": {"send_reminders"},
}
TASK_ACTIONS = {"create_from_pending", "create_from_emails", "create_from_documents", "auto_assign"}


def _agent_or_404(key: str):
    try:
        return get_agent(key)
    except KeyError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Agent '{key}' not found") from None


def _describe(db: Session, impl) -> dict[str, Any]:
    record = impl.record(db)
    data = agent_out(record)
    data["capabilities"] = list(impl.capabilities)
    try:
        data["assigned_work"] = impl.assigned_work(db)
    except Exception as exc:  # never break the control center because one queue query failed
        data["assigned_work"] = {"queue": 0, "label": f"Unavailable: {exc}"}
    return data


def _build_payload(key: str, overrides: dict[str, Any]) -> dict[str, Any]:
    unknown = set(overrides) - ALLOWED_KEYS[key]
    if unknown:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Unsupported payload field(s) for the {key} agent: "
                                                         f"{', '.join(sorted(unknown))}")
    payload = {**DEFAULT_PAYLOADS[key], **overrides}
    for id_key in ("email_ids", "document_ids", "task_ids"):
        if id_key in payload:
            value = payload[id_key]
            if not isinstance(value, list) or not all(isinstance(v, int) for v in value) or len(value) > 500:
                raise HTTPException(status.HTTP_400_BAD_REQUEST, f"{id_key} must be a list of up to 500 integers")
    if key == "task" and payload.get("action") not in TASK_ACTIONS:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"action must be one of: {', '.join(sorted(TASK_ACTIONS))}")
    if "limit" in payload and (not isinstance(payload["limit"], int) or not 1 <= payload["limit"] <= 200):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "limit must be an integer between 1 and 200")
    return payload


@router.get("")
def list_agents(_: User = Depends(require_permissions("agents:read")), db: Session = Depends(get_db)) -> list[dict]:
    data = [_describe(db, impl) for impl in all_agents()]
    db.commit()
    return data


@router.get("/ai/status")
def ai_status(_: User = Depends(require_permissions("agents:read")), db: Session = Depends(get_db)) -> dict:
    return {"provider": settings_service.get_setting(db, "ai.provider"),
            "model": settings_service.effective_ai_model(db),
            "fallback_to_mock": settings_service.get_setting(db, "ai.fallback_to_mock"),
            "providers": provider_catalog()}


@router.post("/ai/test")
def ai_test(user: User = Depends(require_permissions("settings:manage")), db: Session = Depends(get_db)) -> dict:
    ai = AIService(db)
    ai.fallback_enabled = False  # a connection test must report the real provider result
    try:
        result, meta = ai.structured("connection_test", CONNECTION_TEST_SYSTEM, "Connectivity check.", ConnectionTest,
                                     lambda: ConnectionTest(status="ok", message="Mock AI engine is ready."))
    except LLMError as exc:
        log_user_action(db, user, "ai.test_failed", f"AI connection test failed for {ai.provider_name}: {exc}",
                        status="failed", level="warning", commit=True)
        return {"ok": False, "provider": ai.provider_name, "model": ai.model, "message": str(exc)}
    log_user_action(db, user, "ai.test_passed", f"AI connection test passed for {ai.provider_name}", commit=True)
    return {"ok": True, "provider": ai.provider_name, "model": ai.model, "message": result.message,
            "duration_ms": meta.duration_ms}


@router.post("/manager/orchestrate")
def orchestrate(payload: OrchestrateRequest, user: User = Depends(require_permissions("agents:control")),
                db: Session = Depends(get_db)) -> dict:
    return run_agent(db, "manager", {"goal": payload.goal, "include_report": payload.include_report,
                                     "report_type": payload.report_type}, user)


@router.get("/{key}")
def get_agent_detail(key: str, _: User = Depends(require_permissions("agents:read")),
                     db: Session = Depends(get_db)) -> dict:
    data = _describe(db, _agent_or_404(key))
    db.commit()
    return data


@router.get("/{key}/history")
def agent_history(
    key: str,
    status_filter: Optional[str] = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _: User = Depends(require_permissions("agents:read")),
    db: Session = Depends(get_db),
) -> dict:
    _agent_or_404(key)
    stmt = select(ExecutionLog).where(ExecutionLog.agent_key == key)
    if status_filter:
        stmt = stmt.where(ExecutionLog.status == status_filter)
    rows, total = paginate(db, stmt, page, page_size, (ExecutionLog.created_at.desc(), ExecutionLog.id.desc()))
    return {"items": [log_out(r) for r in rows], "total": total, "page": page, "page_size": page_size}


@router.post("/{key}/run")
def run_agent_now(key: str, payload: AgentRunRequest, user: User = Depends(require_permissions("agents:control")),
                  db: Session = Depends(get_db)) -> dict:
    _agent_or_404(key)
    agent_payload = _build_payload(key, payload.payload)
    log_user_action(db, user, "agent.manual_run", f"Started the {key} agent manually", details=agent_payload,
                    commit=True)
    return run_agent(db, key, agent_payload, user)


def _set_enabled(db: Session, key: str, user: User, enabled: bool) -> dict:
    impl = _agent_or_404(key)
    record: Agent = impl.record(db)
    record.enabled = enabled
    if enabled and record.status in ("paused", "error"):
        record.status = "idle"
    elif not enabled:
        record.status = "paused"
    verb = "enabled" if enabled else "paused"
    log_user_action(db, user, f"agent.{verb}", f"{impl.name} {verb}", entity_type="agent", entity_id=record.id)
    db.commit()
    return _describe(db, impl)


@router.post("/{key}/enable")
def enable_agent(key: str, user: User = Depends(require_permissions("agents:control")),
                 db: Session = Depends(get_db)) -> dict:
    return _set_enabled(db, key, user, True)


@router.post("/{key}/pause")
def pause_agent(key: str, user: User = Depends(require_permissions("agents:control")),
                db: Session = Depends(get_db)) -> dict:
    return _set_enabled(db, key, user, False)
