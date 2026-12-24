"""Convert ORM objects into JSON-ready dictionaries for API responses."""
from __future__ import annotations

from typing import Any, overload

from app.core.constants import OPEN_TASK_STATUSES
from app.core.permissions import permissions_for
from app.database.models import (
    Agent, Approval, Department, Document, Email, ExecutionLog, IntegrationConnection,
    Notification, Report, Task, TaskHistory, User, Workflow, WorkflowRun,
)
from app.database.session import utcnow
from app.schemas.common import iso


@overload
def department_out(dept: Department) -> dict[str, Any]: ...
@overload
def department_out(dept: Department | None) -> dict[str, Any] | None: ...
def department_out(dept: Department | None) -> dict[str, Any] | None:
    if dept is None:
        return None
    return {"id": dept.id, "name": dept.name, "description": dept.description or "", "created_at": iso(dept.created_at)}


def user_brief(user: User | None) -> dict[str, Any] | None:
    if user is None:
        return None
    return {"id": user.id, "full_name": user.full_name, "email": user.email, "role": user.role}


def user_out(user: User, include_permissions: bool = False) -> dict[str, Any]:
    data = {
        "id": user.id,
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role,
        "job_title": user.job_title or "",
        "department_id": user.department_id,
        "department": user.department.name if user.department else None,
        "is_active": user.is_active,
        "last_login_at": iso(user.last_login_at),
        "created_at": iso(user.created_at),
    }
    if include_permissions:
        data["permissions"] = permissions_for(user.role)
    return data


def task_is_overdue(task: Task) -> bool:
    return bool(task.due_date and task.status in OPEN_TASK_STATUSES and task.due_date < utcnow())


def task_out(task: Task) -> dict[str, Any]:
    return {
        "id": task.id,
        "title": task.title,
        "description": task.description or "",
        "status": task.status,
        "base_priority": task.base_priority,
        "priority": task.priority,
        "priority_score": task.priority_score,
        "priority_factors": task.priority_factors or [],
        "due_date": iso(task.due_date),
        "assignee_id": task.assignee_id,
        "assignee": user_brief(task.assignee),
        "department_id": task.department_id,
        "department": task.department.name if task.department else None,
        "created_by_id": task.created_by_id,
        "created_by": task.creator.full_name if task.creator else (task.created_by_agent or "System"),
        "created_by_agent": task.created_by_agent,
        "source": task.source,
        "source_id": task.source_id,
        "is_overdue": task_is_overdue(task),
        "escalated": task.escalated,
        "escalation_level": task.escalation_level,
        "tags": task.tags or [],
        "estimated_hours": task.estimated_hours,
        "duplicate_of_id": task.duplicate_of_id,
        "started_at": iso(task.started_at),
        "completed_at": iso(task.completed_at),
        "created_at": iso(task.created_at),
        "updated_at": iso(task.updated_at),
    }


def task_history_out(entry: TaskHistory) -> dict[str, Any]:
    return {
        "id": entry.id,
        "task_id": entry.task_id,
        "actor": entry.actor,
        "user_id": entry.user_id,
        "action": entry.action,
        "field": entry.field,
        "old_value": entry.old_value,
        "new_value": entry.new_value,
        "note": entry.note,
        "created_at": iso(entry.created_at),
    }


def email_out(email: Email, include_body: bool = True) -> dict[str, Any]:
    data = {
        "id": email.id,
        "provider": email.provider,
        "external_id": email.external_id,
        "sender_email": email.sender_email,
        "sender_name": email.sender_name or "",
        "recipients": email.recipients or "",
        "subject": email.subject,
        "received_at": iso(email.received_at),
        "status": email.status,
        "category": email.category,
        "is_urgent": email.is_urgent,
        "urgency_score": email.urgency_score,
        "urgency_reason": email.urgency_reason,
        "summary": email.summary,
        "action_items": email.action_items or [],
        "deadlines": email.deadlines or [],
        "sentiment": email.sentiment,
        "requires_action": email.requires_action,
        "department_id": email.department_id,
        "department": email.department.name if email.department else None,
        "tasks_generated": email.tasks_generated,
        "tasks_created": email.tasks_created,
        "ai_provider": email.ai_provider,
        "processed_at": iso(email.processed_at),
        "error": email.error,
        "created_at": iso(email.created_at),
        "preview": (email.body or "")[:160],
    }
    if include_body:
        data["body"] = email.body
        data["reply_draft"] = email.reply_draft
    return data


def document_out(doc: Document, include_text: bool = False) -> dict[str, Any]:
    data = {
        "id": doc.id,
        "original_name": doc.original_name,
        "file_type": doc.file_type,
        "mime_type": doc.mime_type,
        "size_bytes": doc.size_bytes,
        "source": doc.source,
        "status": doc.status,
        "doc_type": doc.doc_type,
        "summary": doc.summary,
        "key_points": doc.key_points or [],
        "entities": doc.entities or {},
        "deadlines": doc.deadlines or [],
        "action_items": doc.action_items or [],
        "page_count": doc.page_count,
        "word_count": doc.word_count,
        "tasks_generated": doc.tasks_generated,
        "tasks_created": doc.tasks_created,
        "department_id": doc.department_id,
        "department": doc.department.name if doc.department else None,
        "uploaded_by": user_brief(doc.uploaded_by),
        "ai_provider": doc.ai_provider,
        "error": doc.error,
        "processed_at": iso(doc.processed_at),
        "created_at": iso(doc.created_at),
    }
    if include_text:
        data["extracted_text"] = doc.extracted_text or ""
    return data


def agent_out(agent: Agent) -> dict[str, Any]:
    success_rate = round(agent.successful_runs / agent.total_runs * 100, 1) if agent.total_runs else None
    return {
        "id": agent.id,
        "key": agent.key,
        "name": agent.name,
        "description": agent.description,
        "status": agent.status,
        "enabled": agent.enabled,
        "total_runs": agent.total_runs,
        "successful_runs": agent.successful_runs,
        "failed_runs": agent.failed_runs,
        "success_rate": success_rate,
        "avg_processing_ms": round(agent.avg_processing_ms or 0, 1),
        "last_duration_ms": round(agent.last_duration_ms, 1) if agent.last_duration_ms is not None else None,
        "last_run_at": iso(agent.last_run_at),
        "last_error": agent.last_error,
        "last_error_at": iso(agent.last_error_at),
        "last_result_summary": agent.last_result_summary,
        "config": agent.config or {},
    }


def workflow_out(wf: Workflow, stats: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "id": wf.id,
        "key": wf.key,
        "name": wf.name,
        "description": wf.description or "",
        "is_builtin": wf.is_builtin,
        "is_active": wf.is_active,
        "trigger_type": wf.trigger_type,
        "trigger_event": wf.trigger_event,
        "schedule_interval_minutes": wf.schedule_interval_minutes,
        "condition_match": wf.condition_match,
        "conditions": wf.conditions or [],
        "steps": wf.steps or [],
        "max_retries": wf.max_retries,
        "retry_delay_seconds": wf.retry_delay_seconds,
        "last_run_at": iso(wf.last_run_at),
        "next_run_at": iso(wf.next_run_at),
        "created_at": iso(wf.created_at),
        "updated_at": iso(wf.updated_at),
        "stats": stats or {},
    }


def workflow_run_out(run: WorkflowRun, include_context: bool = False) -> dict[str, Any]:
    steps = run.workflow.steps if run.workflow else []
    data = {
        "id": run.id,
        "workflow_id": run.workflow_id,
        "workflow_name": run.workflow.name if run.workflow else None,
        "status": run.status,
        "trigger_source": run.trigger_source,
        "triggered_by": user_brief(run.triggered_by),
        "current_step": run.current_step,
        "total_steps": len(steps or []),
        "current_step_name": (steps[run.current_step].get("name") or steps[run.current_step].get("type"))
        if steps and run.current_step < len(steps) else None,
        "attempts": run.attempts,
        "total_retries": run.total_retries,
        "error": run.error,
        "next_retry_at": iso(run.next_retry_at),
        "started_at": iso(run.started_at),
        "finished_at": iso(run.finished_at),
        "duration_ms": round(run.duration_ms, 1) if run.duration_ms is not None else None,
        "created_at": iso(run.created_at),
        "step_results": run.step_results or [],
    }
    if include_context:
        data["context"] = run.context or {}
    return data


def approval_out(approval: Approval) -> dict[str, Any]:
    return {
        "id": approval.id,
        "title": approval.title,
        "description": approval.description or "",
        "action_type": approval.action_type,
        "provider": approval.provider,
        "payload": approval.payload or {},
        "risk_level": approval.risk_level,
        "status": approval.status,
        "requested_by": approval.requested_by,
        "requested_by_user": user_brief(approval.requested_by_user),
        "workflow_run_id": approval.workflow_run_id,
        "step_index": approval.step_index,
        "entity_type": approval.entity_type,
        "entity_id": approval.entity_id,
        "decided_by": user_brief(approval.decided_by),
        "decided_at": iso(approval.decided_at),
        "decision_note": approval.decision_note,
        "record_hash": approval.record_hash,
        "executed": approval.executed,
        "execution_status": approval.execution_status,
        "execution_result": approval.execution_result or {},
        "created_at": iso(approval.created_at),
    }


def notification_out(n: Notification) -> dict[str, Any]:
    return {
        "id": n.id,
        "title": n.title,
        "message": n.message,
        "type": n.type,
        "category": n.category,
        "link": n.link,
        "is_read": n.is_read,
        "created_at": iso(n.created_at),
    }


def log_out(log: ExecutionLog) -> dict[str, Any]:
    return {
        "id": log.id,
        "actor_type": log.actor_type,
        "actor_name": log.actor_name,
        "agent_key": log.agent_key,
        "user_id": log.user_id,
        "workflow_run_id": log.workflow_run_id,
        "action": log.action,
        "entity_type": log.entity_type,
        "entity_id": log.entity_id,
        "status": log.status,
        "level": log.level,
        "message": log.message,
        "details": log.details or {},
        "duration_ms": round(log.duration_ms, 1) if log.duration_ms is not None else None,
        "created_at": iso(log.created_at),
    }


def integration_out(conn: IntegrationConnection | None, provider: str, meta: dict[str, Any]) -> dict[str, Any]:
    return {
        "provider": provider,
        **meta,
        "status": conn.status if conn else "disconnected",
        "mode": conn.mode if conn else None,
        "access_mode": conn.access_mode if conn else "read_only",
        "account_email": conn.account_email if conn else None,
        "scopes": conn.scopes if conn else [],
        "last_sync_at": iso(conn.last_sync_at) if conn else None,
        "last_error": conn.last_error if conn else None,
        "connected_at": iso(conn.updated_at) if conn and conn.status == "connected" else None,
        "needs_reauth": bool((conn.settings or {}).get("needs_reauth")) if conn else False,
    }


def report_out(report: Report, include_data: bool = True) -> dict[str, Any]:
    data = {
        "id": report.id,
        "report_type": report.report_type,
        "title": report.title,
        "period_start": iso(report.period_start),
        "period_end": iso(report.period_end),
        "narrative": report.narrative or {},
        "generated_by": report.generated_by,
        "created_at": iso(report.created_at),
    }
    if include_data:
        data["data"] = report.data or {}
    return data
