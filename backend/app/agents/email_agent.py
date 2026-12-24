"""Email Agent: categorises email, detects urgency, extracts deadlines/action items, drafts replies."""
from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents import heuristics, prompts
from app.agents.base import AgentContext, BaseAgent
from app.database.models import Email
from app.database.session import utcnow
from app.schemas.ai import EmailAnalysis
from app.services import task_service
from app.services.notification_service import notify_roles


class EmailAgent(BaseAgent):
    key = "email"
    name = "Email Agent"
    description = "Reads and categorises incoming email, identifies urgent requests, extracts deadlines and " \
                  "action items, and drafts summaries and replies."
    capabilities = ("categorize", "urgency_detection", "deadline_extraction", "action_items", "summaries",
                    "reply_drafts")

    def assigned_work(self, db: Session) -> dict[str, Any]:
        queue = db.scalar(select(func.count(Email.id)).where(Email.status == "new")) or 0
        urgent = db.scalar(select(func.count(Email.id)).where(Email.status == "new", Email.subject.ilike("%urgent%"))) or 0
        return {"queue": queue, "label": f"{queue} unprocessed email(s)" + (f", {urgent} flagged urgent" if urgent else "")}

    def analyze(self, db: Session, email: Email, ctx: AgentContext) -> EmailAnalysis:
        ref = email.received_at or utcnow()
        body, truncated = ctx.llm.prepare_text(email.body or "")
        sender = f"{email.sender_name} <{email.sender_email}>" if email.sender_name else email.sender_email
        analysis, meta = ctx.llm.structured(
            "email_analysis",
            prompts.EMAIL_SYSTEM.format(departments=self.department_names(db)),
            prompts.email_prompt(email.subject, body, sender, ref),
            EmailAnalysis,
            lambda: heuristics.analyze_email(email.subject, email.body or "", email.sender_name, email.sender_email, ref),
            input_truncated=truncated,
        )
        email.ai_provider = "mock (fallback)" if meta.used_fallback else meta.provider
        return analysis

    def apply(self, db: Session, email: Email, analysis: EmailAnalysis) -> None:
        email.category = analysis.category
        email.is_urgent = analysis.is_urgent
        email.urgency_score = analysis.urgency_score
        email.urgency_reason = analysis.urgency_reason
        email.summary = analysis.summary
        email.action_items = [a.model_dump() for a in analysis.action_items]
        email.deadlines = [d.model_dump() for d in analysis.deadlines]
        email.sentiment = analysis.sentiment
        email.requires_action = analysis.requires_action
        email.reply_draft = analysis.reply_draft
        dept = task_service.department_by_name(db, analysis.suggested_department) \
            or task_service.department_by_name(db, heuristics.suggest_department(analysis.category, email.body or ""))
        email.department_id = dept.id if dept else None
        email.status = "processed"
        email.processed_at = utcnow()
        email.error = None

    def execute(self, db: Session, payload: dict[str, Any], ctx: AgentContext) -> dict[str, Any]:
        ids = payload.get("email_ids")
        force = bool(payload.get("force"))
        stmt = select(Email).order_by(Email.received_at)
        if ids:
            stmt = stmt.where(Email.id.in_(ids))
            if not force:
                stmt = stmt.where(Email.status.in_(("new", "failed")))
        else:
            stmt = stmt.where(Email.status.in_(("new", "failed"))).limit(int(payload.get("limit", 50)))
        emails = list(db.scalars(stmt))
        processed, urgent, failed, actionable = [], [], [], []
        for email in emails:
            try:
                analysis = self.analyze(db, email, ctx)
                self.apply(db, email, analysis)
                processed.append(email.id)
                if analysis.requires_action:
                    actionable.append(email.id)
                if analysis.is_urgent:
                    urgent.append(email.id)
                    notify_roles(db, ("admin", "manager"), "Urgent email received",
                                 f"\"{email.subject}\" from {email.sender_name or email.sender_email}: "
                                 f"{analysis.urgency_reason}", type="warning", category="email",
                                 link=f"#/emails?email={email.id}", department_id=email.department_id,
                                 dedupe_key=f"urgent-email:{email.id}", dedupe_hours=720)
            except Exception as exc:  # keep processing the rest of the batch
                email.status = "failed"
                email.error = str(exc)[:500]
                failed.append({"email_id": email.id, "error": str(exc)[:200]})
            db.flush()
        db.commit()
        summary = f"Processed {len(processed)} email(s): {len(urgent)} urgent, {len(actionable)} need action"
        if failed:
            summary += f", {len(failed)} failed"
        if not emails:
            summary = "No emails awaiting processing"
        return {"summary": summary, "processed": len(processed), "email_ids": processed, "urgent_count": len(urgent),
                "urgent_email_ids": urgent, "actionable_email_ids": actionable, "failed": failed}
