"""Workflow step catalogue: handlers, parameters and approval builders for sensitive steps."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any, Callable, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.base import AgentContext
from app.database.models import Approval, Task, User, WorkflowRun
from app.database.session import utcnow
from app.services import email_service, integration_service, task_service
from app.services.notification_service import notify_roles, notify_user
from app.workflows.conditions import render


@dataclass
class StepContext:
    db: Session
    run: WorkflowRun
    step: dict[str, Any]
    params: dict[str, Any]
    context: dict[str, Any]
    agent_ctx: AgentContext
    approval: Optional[Approval] = None


@dataclass
class StepType:
    key: str
    label: str
    description: str
    category: str
    handler: Callable[[StepContext], dict[str, Any]]
    params: list[dict[str, Any]] = field(default_factory=list)
    outputs: list[str] = field(default_factory=list)
    sensitive: bool = False
    approval_builder: Optional[Callable[[StepContext], dict[str, Any]]] = None

    def as_dict(self) -> dict[str, Any]:
        return {"key": self.key, "label": self.label, "description": self.description, "category": self.category,
                "params": self.params, "outputs": self.outputs, "sensitive": self.sensitive}


def _agent(key: str):
    from app.agents.registry import get_agent

    return get_agent(key)


def _ids(context: dict[str, Any], *keys: str) -> Optional[list[int]]:
    for key in keys:
        value = context.get(key)
        if value:
            return [int(v) for v in value]
    return None


# --------------------------------------------------------------------------- AI / task steps
def analyze_emails(sc: StepContext) -> dict[str, Any]:
    ids = _ids(sc.context, "email_ids")
    result = _agent("email").run(sc.db, {"email_ids": ids} if ids else {}, sc.agent_ctx)
    return {"emails_analyzed": result["processed"], "urgent_count": result["urgent_count"],
            "actionable_count": len(result["actionable_email_ids"]),
            "actionable_email_ids": result["actionable_email_ids"], "email_ids": ids or result["email_ids"]}


def _emit_task_created(sc: StepContext, result: dict[str, Any], source: str) -> None:
    if result["created_task_ids"]:
        from app.workflows import events

        events.emit(sc.db, "task.created", {"task_ids": result["created_task_ids"], "task_count": result["tasks_created"],
                                            "unassigned_count": result["unassigned_count"], "source": source},
                    parent_run_id=sc.run.id)


def create_tasks_from_emails(sc: StepContext) -> dict[str, Any]:
    ids = _ids(sc.context, "actionable_email_ids", "email_ids")
    payload = {"action": "create_from_emails", "auto_assign": bool(sc.params.get("auto_assign"))}
    if ids:
        payload["email_ids"] = ids
    result = _agent("task").run(sc.db, payload, sc.agent_ctx)
    _emit_task_created(sc, result, "email")
    return {"tasks_created": result["tasks_created"], "task_ids": result["created_task_ids"],
            "duplicates_skipped": result["duplicates_skipped"], "assigned_count": result["assigned_count"]}


def analyze_documents(sc: StepContext) -> dict[str, Any]:
    ids = _ids(sc.context, "document_ids")
    result = _agent("document").run(sc.db, {"document_ids": ids} if ids else {}, sc.agent_ctx)
    return {"documents_analyzed": result["processed"], "deadlines_found": result["deadlines_found"],
            "actionable_count": len(result["actionable_document_ids"]),
            "actionable_document_ids": result["actionable_document_ids"], "document_ids": ids or result["document_ids"]}


def create_tasks_from_documents(sc: StepContext) -> dict[str, Any]:
    ids = _ids(sc.context, "actionable_document_ids", "document_ids")
    payload = {"action": "create_from_documents", "auto_assign": bool(sc.params.get("auto_assign"))}
    if ids:
        payload["document_ids"] = ids
    result = _agent("task").run(sc.db, payload, sc.agent_ctx)
    _emit_task_created(sc, result, "document")
    return {"tasks_created": result["tasks_created"], "task_ids": result["created_task_ids"],
            "duplicates_skipped": result["duplicates_skipped"], "assigned_count": result["assigned_count"]}


def auto_assign_tasks(sc: StepContext) -> dict[str, Any]:
    scope = sc.params.get("scope", "trigger")
    ids = _ids(sc.context, "task_ids") if scope == "trigger" else None
    payload: dict[str, Any] = {"action": "auto_assign"}
    if ids:
        payload["task_ids"] = ids
    result = _agent("task").run(sc.db, payload, sc.agent_ctx)
    assignees = sorted({a["assignee"] for a in result["assignments"] if a.get("assignee")})
    return {"assigned_count": result["assigned_count"], "assignees": assignees,
            "assigned_task_ids": [a["task_id"] for a in result["assignments"]]}


def score_priorities(sc: StepContext) -> dict[str, Any]:
    result = _agent("priority").run(sc.db, {}, sc.agent_ctx)
    return {"scored": result["scored"], "overdue_count": result["overdue_count"],
            "urgent_count": result["urgent_count"], "newly_overdue": result["newly_overdue"]}


def escalate_overdue(sc: StepContext) -> dict[str, Any]:
    grace = sc.params.get("grace_hours")
    result = task_service.escalate_overdue(sc.db, actor="Workflow Agent",
                                           grace_hours=int(grace) if grace not in (None, "") else None)
    sc.db.commit()
    return result


def generate_report(sc: StepContext) -> dict[str, Any]:
    result = _agent("reporting").run(sc.db, {"report_type": sc.params.get("report_type", "daily")}, sc.agent_ctx)
    return {"report_id": result["report_id"], "report_title": result["report_title"],
            "report_headline": result["report_headline"], "report_summary": result["report_summary"]}


def run_monitoring(sc: StepContext) -> dict[str, Any]:
    result = _agent("monitoring").run(sc.db, {}, sc.agent_ctx)
    return {"health_score": result["health_score"], "alert_count": result["alert_count"]}


# --------------------------------------------------------------------------- notifications
def _recipient_users(db: Session, recipients: str, context: dict[str, Any]) -> list[User]:
    if recipients == "assignees":
        ids = set()
        for key in ("task_ids", "assigned_task_ids", "escalated_task_ids"):
            for task_id in context.get(key) or []:
                task = db.get(Task, int(task_id))
                if task is not None and task.assignee_id:
                    ids.add(task.assignee_id)
        return [u for u in (db.get(User, i) for i in ids) if u is not None and u.is_active]
    roles = {"admins": ("admin",), "managers": ("manager",), "leadership": ("admin", "manager"),
             "everyone": ("admin", "manager", "employee")}.get(recipients, ("admin", "manager"))
    return list(db.scalars(select(User).where(User.is_active.is_(True), User.role.in_(roles))))


def notify(sc: StepContext) -> dict[str, Any]:
    recipients = sc.params.get("recipients", "leadership")
    title = render(sc.params.get("title") or f"Workflow update: {sc.run.workflow.name}", sc.context)
    message = render(sc.params.get("message") or "", sc.context)
    kind = sc.params.get("type", "info")
    users = _recipient_users(sc.db, recipients, sc.context)
    for user in users:
        notify_user(sc.db, user.id, title, message, type=kind, category="workflow",
                    link=sc.params.get("link") or "#/workflows")
    sc.db.commit()
    return {"notifications_sent": len(users)}


# --------------------------------------------------------------------------- sensitive steps
def build_gate_approval(sc: StepContext) -> dict[str, Any]:
    return {"title": render(sc.params.get("title") or f"Approve workflow step in {sc.run.workflow.name}", sc.context),
            "description": render(sc.params.get("description") or "This workflow requires human approval to continue.",
                                  sc.context),
            "action_type": "workflow_gate", "risk_level": sc.params.get("risk_level", "medium"), "payload": {}}


def approval_gate(sc: StepContext) -> dict[str, Any]:
    decided_by = sc.approval.decided_by.full_name if sc.approval and sc.approval.decided_by else None
    return {"approved_by": decided_by}


def _resolve_recipients(db: Session, value: str) -> list[str]:
    value = (value or "").strip()
    if value in ("leadership", "admins", "managers", "everyone"):
        return [u.email for u in _recipient_users(db, value, {})]
    return [addr.strip() for addr in value.split(",") if "@" in addr]


def build_email_approval(sc: StepContext) -> dict[str, Any]:
    to = _resolve_recipients(sc.db, render(sc.params.get("to", "leadership"), sc.context))
    if not to:
        raise ValueError("send_email step has no valid recipients")
    subject = render(sc.params.get("subject") or f"{sc.run.workflow.name}", sc.context)
    body = render(sc.params.get("body") or "", sc.context)
    provider = sc.params.get("provider") or "auto"
    provider = email_service.default_mail_provider(sc.db) if provider == "auto" else provider
    return {"title": f"Send email: {subject}", "action_type": "send_email", "provider": provider,
            "description": f"Workflow '{sc.run.workflow.name}' wants to send an email to {', '.join(to[:5])}"
                           f"{'…' if len(to) > 5 else ''} via {provider or 'no connected provider'}.",
            "risk_level": sc.params.get("risk_level", "medium"),
            "payload": {"to": to, "subject": subject, "body": body}}


def build_calendar_approval(sc: StepContext) -> dict[str, Any]:
    title = render(sc.params.get("title") or sc.run.workflow.name, sc.context)
    start = (utcnow() + timedelta(hours=float(sc.params.get("start_in_hours", 24)))).replace(second=0, microsecond=0)
    end = start + timedelta(minutes=int(sc.params.get("duration_minutes", 30)))
    attendees = _resolve_recipients(sc.db, render(sc.params.get("attendees", "leadership"), sc.context))
    return {"title": f"Create calendar event: {title}", "action_type": "create_calendar_event",
            "provider": "google_calendar", "risk_level": sc.params.get("risk_level", "low"),
            "description": f"Workflow '{sc.run.workflow.name}' wants to create a calendar event on "
                           f"{start:%a %b %d %H:%M} UTC.",
            "payload": {"title": title, "start": start.isoformat() + "Z", "end": end.isoformat() + "Z",
                        "attendees": attendees, "description": render(sc.params.get("description", ""), sc.context)}}


def execute_external(sc: StepContext) -> dict[str, Any]:
    if sc.approval is None or sc.approval.status != "approved":
        raise PermissionError("This external action requires an approved request")
    result = integration_service.execute_approved_action(sc.db, sc.approval)
    sc.db.commit()
    return {"external_result": result}


PARAM_TEMPLATE_HINT = "Supports {placeholders} from the run context"

STEP_TYPES: dict[str, StepType] = {s.key: s for s in [
    StepType("analyze_emails", "Analyze emails (Email Agent)", "Categorise, score urgency, extract deadlines and "
             "action items for the triggering (or all unprocessed) emails.", "ai", analyze_emails,
             outputs=["emails_analyzed", "urgent_count", "actionable_count", "actionable_email_ids"]),
    StepType("create_tasks_from_emails", "Create tasks from emails (Task Agent)", "Convert email action items into "
             "tasks with duplicate detection.", "tasks", create_tasks_from_emails,
             params=[{"name": "auto_assign", "label": "Assign immediately", "type": "boolean", "default": False}],
             outputs=["tasks_created", "task_ids", "duplicates_skipped"]),
    StepType("analyze_documents", "Analyze documents (Document Agent)", "Extract text, summaries, entities, "
             "deadlines and requests from the triggering documents.", "ai", analyze_documents,
             outputs=["documents_analyzed", "deadlines_found", "actionable_count"]),
    StepType("create_tasks_from_documents", "Create tasks from documents (Task Agent)", "Convert document requests "
             "into tasks with duplicate detection.", "tasks", create_tasks_from_documents,
             params=[{"name": "auto_assign", "label": "Assign immediately", "type": "boolean", "default": False}],
             outputs=["tasks_created", "task_ids", "duplicates_skipped"]),
    StepType("auto_assign_tasks", "Auto-assign tasks (Task Agent)", "Assign unassigned tasks to the least-loaded "
             "employee in the right department.", "tasks", auto_assign_tasks,
             params=[{"name": "scope", "label": "Scope", "type": "select", "options": ["trigger", "all_unassigned"],
                      "default": "trigger"}],
             outputs=["assigned_count", "assignees"]),
    StepType("score_priorities", "Score priorities (Priority Agent)", "Recalculate 0-100 priority scores and detect "
             "overdue work.", "ai", score_priorities, outputs=["scored", "overdue_count", "urgent_count", "newly_overdue"]),
    StepType("escalate_overdue", "Escalate overdue tasks", "Escalate overdue tasks and notify managers.", "tasks",
             escalate_overdue,
             params=[{"name": "grace_hours", "label": "Grace period (hours)", "type": "number", "default": ""}],
             outputs=["overdue_count", "newly_escalated", "escalation_summary"]),
    StepType("generate_report", "Generate report (Reporting Agent)", "Produce a business report with an AI narrative.",
             "ai", generate_report,
             params=[{"name": "report_type", "label": "Report type", "type": "select",
                      "options": ["daily", "weekly", "monthly", "department", "employee", "agent", "workflow"],
                      "default": "daily"}],
             outputs=["report_id", "report_title", "report_headline", "report_summary"]),
    StepType("run_monitoring", "Run health check (Monitoring Agent)", "Check pending work, failures and agent health.",
             "ai", run_monitoring, outputs=["health_score", "alert_count"]),
    StepType("notify", "Send in-app notification", "Notify users inside OpsPilot.", "notify", notify,
             params=[{"name": "recipients", "label": "Recipients", "type": "select",
                      "options": ["leadership", "admins", "managers", "assignees", "everyone"], "default": "leadership"},
                     {"name": "title", "label": "Title", "type": "text", "hint": PARAM_TEMPLATE_HINT},
                     {"name": "message", "label": "Message", "type": "textarea", "hint": PARAM_TEMPLATE_HINT},
                     {"name": "type", "label": "Type", "type": "select",
                      "options": ["info", "success", "warning", "error"], "default": "info"}],
             outputs=["notifications_sent"]),
    StepType("approval_gate", "Require human approval", "Pause the workflow until an approver approves.", "control",
             approval_gate, sensitive=True, approval_builder=build_gate_approval,
             params=[{"name": "title", "label": "Approval title", "type": "text", "hint": PARAM_TEMPLATE_HINT},
                     {"name": "description", "label": "Description", "type": "textarea"},
                     {"name": "risk_level", "label": "Risk", "type": "select", "options": ["low", "medium", "high"],
                      "default": "medium"}],
             outputs=["approved_by"]),
    StepType("send_email", "Send email (external)", "Send an email through Gmail/Outlook. Always requires approval.",
             "external", execute_external, sensitive=True, approval_builder=build_email_approval,
             params=[{"name": "to", "label": "To (leadership/admins/managers or addresses)", "type": "text",
                      "default": "leadership"},
                     {"name": "subject", "label": "Subject", "type": "text", "hint": PARAM_TEMPLATE_HINT},
                     {"name": "body", "label": "Body", "type": "textarea", "hint": PARAM_TEMPLATE_HINT},
                     {"name": "provider", "label": "Provider", "type": "select", "options": ["auto", "gmail", "outlook"],
                      "default": "auto"}],
             outputs=["external_result"]),
    StepType("create_calendar_event", "Create calendar event (external)", "Create a Google Calendar event. Always "
             "requires approval.", "external", execute_external, sensitive=True,
             approval_builder=build_calendar_approval,
             params=[{"name": "title", "label": "Event title", "type": "text", "hint": PARAM_TEMPLATE_HINT},
                     {"name": "start_in_hours", "label": "Starts in (hours)", "type": "number", "default": 24},
                     {"name": "duration_minutes", "label": "Duration (minutes)", "type": "number", "default": 30},
                     {"name": "attendees", "label": "Attendees", "type": "text", "default": "leadership"}],
             outputs=["external_result"]),
]}

EVENTS: dict[str, dict[str, Any]] = {
    "email.received": {"label": "Email received", "fields": ["email_count", "provider"]},
    "document.uploaded": {"label": "Document uploaded", "fields": ["document_count", "source"]},
    "task.created": {"label": "Task created", "fields": ["task_count", "unassigned_count", "source"]},
}
