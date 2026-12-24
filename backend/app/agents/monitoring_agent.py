"""Monitoring Agent: watches pending work, failed workflows and agent health; raises operational alerts."""
from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents.base import AgentContext, BaseAgent
from app.core.constants import OPEN_TASK_STATUSES
from app.database.models import Agent, Approval, Document, Email, Task, WorkflowRun
from app.database.session import utcnow
from app.schemas.common import iso
from app.services import settings_service, task_service
from app.services.notification_service import notify_leadership

SEVERITY_PENALTY = {"critical": 20, "warning": 8, "info": 0}


class MonitoringAgent(BaseAgent):
    key = "monitoring"
    name = "Monitoring Agent"
    description = "Continuously monitors pending work, overdue tasks, failed workflows, stale approvals and " \
                  "agent health, and raises operational alerts and scheduled reminders."
    capabilities = ("pending_work_monitoring", "failed_workflow_detection", "operational_alerts",
                    "scheduled_notifications")

    def assigned_work(self, db: Session) -> dict[str, Any]:
        last = settings_service.get_internal(db, "monitoring.last_result") or {}
        alerts = len(last.get("alerts", []))
        return {"queue": alerts, "label": f"{alerts} active alert(s), health score {last.get('health_score', 'n/a')}"}

    def collect(self, db: Session) -> dict[str, Any]:
        now = utcnow()
        stale_email_hours = settings_service.get_setting(db, "monitoring.stale_email_hours")
        stale_approval_hours = settings_service.get_setting(db, "monitoring.stale_approval_hours")

        def count(stmt) -> int:
            return db.scalar(stmt) or 0

        open_filter = Task.status.in_(OPEN_TASK_STATUSES)
        metrics: dict[str, Any] = {
            "open_tasks": count(select(func.count(Task.id)).where(open_filter)),
            "overdue_tasks": count(select(func.count(Task.id)).where(open_filter, Task.due_date < now)),
            "critical_tasks": count(select(func.count(Task.id)).where(open_filter, Task.priority == "critical")),
            "unassigned_tasks": count(select(func.count(Task.id)).where(open_filter, Task.assignee_id.is_(None))),
            "due_soon_unassigned": count(select(func.count(Task.id)).where(
                open_filter, Task.assignee_id.is_(None), Task.due_date.is_not(None),
                Task.due_date < now + timedelta(hours=24))),
            "unprocessed_emails": count(select(func.count(Email.id)).where(Email.status == "new")),
            "stale_emails": count(select(func.count(Email.id)).where(
                Email.status == "new", Email.received_at < now - timedelta(hours=stale_email_hours))),
            "failed_emails": count(select(func.count(Email.id)).where(Email.status == "failed")),
            "unprocessed_documents": count(select(func.count(Document.id)).where(Document.status == "uploaded")),
            "failed_documents": count(select(func.count(Document.id)).where(Document.status == "failed")),
            "pending_approvals": count(select(func.count(Approval.id)).where(Approval.status == "pending")),
            "stale_approvals": count(select(func.count(Approval.id)).where(
                Approval.status == "pending", Approval.created_at < now - timedelta(hours=stale_approval_hours))),
            "failed_workflows_24h": count(select(func.count(WorkflowRun.id)).where(
                WorkflowRun.status == "failed", WorkflowRun.created_at >= now - timedelta(hours=24))),
            "stuck_workflows": count(select(func.count(WorkflowRun.id)).where(
                WorkflowRun.status == "running", WorkflowRun.started_at < now - timedelta(minutes=30))),
            "retrying_workflows": count(select(func.count(WorkflowRun.id)).where(WorkflowRun.status == "retrying")),
        }
        agents = list(db.scalars(select(Agent)))
        metrics["agents_in_error"] = [a.name for a in agents if a.status == "error"]
        metrics["agents_paused"] = [a.name for a in agents if not a.enabled]
        return metrics

    @staticmethod
    def evaluate(metrics: dict[str, Any], stale_email_hours: int, stale_approval_hours: int) -> list[dict[str, Any]]:
        alerts: list[dict[str, Any]] = []

        def alert(code: str, severity: str, message: str, link: str, count: int) -> None:
            alerts.append({"code": code, "severity": severity, "message": message, "link": link, "count": count})

        if metrics["overdue_tasks"]:
            alert("overdue_tasks", "critical" if metrics["overdue_tasks"] >= 5 else "warning",
                  f"{metrics['overdue_tasks']} task(s) are overdue", "#/tasks?overdue=1", metrics["overdue_tasks"])
        if metrics["due_soon_unassigned"]:
            alert("unassigned_due_soon", "warning",
                  f"{metrics['due_soon_unassigned']} unassigned task(s) are due within 24 hours", "#/tasks",
                  metrics["due_soon_unassigned"])
        if metrics["failed_workflows_24h"]:
            alert("failed_workflows", "critical", f"{metrics['failed_workflows_24h']} workflow run(s) failed in the last 24h",
                  "#/workflows", metrics["failed_workflows_24h"])
        if metrics["stuck_workflows"]:
            alert("stuck_workflows", "warning", f"{metrics['stuck_workflows']} workflow run(s) running for over 30 minutes",
                  "#/workflows", metrics["stuck_workflows"])
        if metrics["stale_emails"]:
            alert("stale_emails", "warning",
                  f"{metrics['stale_emails']} email(s) unprocessed for more than {stale_email_hours}h", "#/emails",
                  metrics["stale_emails"])
        if metrics["failed_emails"] or metrics["failed_documents"]:
            total = metrics["failed_emails"] + metrics["failed_documents"]
            alert("processing_failures", "warning", f"{total} email/document processing failure(s) need attention",
                  "#/logs", total)
        if metrics["stale_approvals"]:
            alert("stale_approvals", "warning",
                  f"{metrics['stale_approvals']} approval(s) pending for more than {stale_approval_hours}h",
                  "#/approvals", metrics["stale_approvals"])
        if metrics["agents_in_error"]:
            alert("agent_errors", "critical", f"Agents reporting errors: {', '.join(metrics['agents_in_error'])}",
                  "#/agents", len(metrics["agents_in_error"]))
        if metrics["agents_paused"]:
            alert("agents_paused", "info", f"Paused agents: {', '.join(metrics['agents_paused'])}", "#/agents",
                  len(metrics["agents_paused"]))
        if metrics["unprocessed_documents"]:
            alert("pending_documents", "info", f"{metrics['unprocessed_documents']} document(s) awaiting analysis",
                  "#/documents", metrics["unprocessed_documents"])
        return alerts

    def execute(self, db: Session, payload: dict[str, Any], ctx: AgentContext) -> dict[str, Any]:
        stale_email_hours = settings_service.get_setting(db, "monitoring.stale_email_hours")
        stale_approval_hours = settings_service.get_setting(db, "monitoring.stale_approval_hours")
        metrics = self.collect(db)
        alerts = self.evaluate(metrics, stale_email_hours, stale_approval_hours)
        health = max(0, 100 - sum(SEVERITY_PENALTY[a["severity"]] for a in alerts))
        notified = 0
        bucket = utcnow().strftime("%Y-%m-%d")
        for item in alerts:
            if item["severity"] in ("warning", "critical"):
                notified += notify_leadership(
                    db, f"Operational alert: {item['message']}", f"Detected by the Monitoring Agent ({item['severity']}).",
                    type="error" if item["severity"] == "critical" else "warning", category="alert", link=item["link"],
                    dedupe_key=f"alert:{item['code']}:{item['count']}:{bucket}", dedupe_hours=12)
        reminders = 0
        if payload.get("send_reminders", True) and settings_service.get_setting(db, "notifications.deadline_reminders"):
            reminders = task_service.send_deadline_reminders(db, settings_service.get_setting(db, "tasks.reminder_hours"))
        result = {"health_score": health, "alerts": alerts, "metrics": metrics, "checked_at": iso(utcnow()),
                  "notifications_sent": notified, "reminders_sent": reminders}
        settings_service.set_internal(db, "monitoring.last_result", result)
        db.commit()
        critical = sum(1 for a in alerts if a["severity"] == "critical")
        summary = f"Health score {health}/100 – {len(alerts)} alert(s) ({critical} critical), {reminders} reminder(s) sent"
        return {"summary": summary, **result, "alert_count": len(alerts)}
