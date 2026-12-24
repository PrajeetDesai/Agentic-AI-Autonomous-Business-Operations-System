"""Reporting Agent: builds business reports and writes an executive narrative."""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents import heuristics, prompts
from app.agents.base import AgentContext, BaseAgent
from app.database.models import Report
from app.schemas.ai import ReportNarrative
from app.services import report_service
from app.services.notification_service import notify_leadership

REPORT_TYPES = {
    "daily": ("daily", "Daily Business Summary"),
    "weekly": ("weekly", "Weekly Operations Report"),
    "monthly": ("monthly", "Monthly Operations Report"),
    "department": ("weekly", "Department Performance Report"),
    "employee": ("weekly", "Employee Task Performance Report"),
    "agent": ("weekly", "AI Agent Performance Report"),
    "workflow": ("weekly", "Workflow Statistics Report"),
}


class ReportingAgent(BaseAgent):
    key = "reporting"
    name = "Reporting Agent"
    description = "Generates daily, weekly and monthly business reports, department and employee performance " \
                  "analysis, and executive narratives."
    capabilities = ("daily_reports", "weekly_reports", "monthly_reports", "performance_analysis", "narratives")

    def assigned_work(self, db: Session) -> dict[str, Any]:
        total = db.scalar(select(func.count(Report.id))) or 0
        last = db.scalar(select(Report.created_at).order_by(Report.created_at.desc()).limit(1))
        label = f"{total} report(s) generated" + (f", last {last:%b %d %H:%M} UTC" if last else "")
        return {"queue": 0, "label": label}

    def execute(self, db: Session, payload: dict[str, Any], ctx: AgentContext) -> dict[str, Any]:
        report_type = payload.get("report_type", "daily")
        if report_type not in REPORT_TYPES:
            raise ValueError(f"Unknown report type '{report_type}'")
        period, title_prefix = REPORT_TYPES[report_type]
        data = report_service.build_report_data(db, period)
        metrics_for_ai = {k: data[k] for k in ("tasks", "emails", "documents", "workflows", "approvals",
                                               "top_department")}
        if report_type in ("department", "employee", "agent", "workflow"):
            section = {"department": "departments", "employee": "employees", "agent": "agents",
                       "workflow": "workflow_breakdown"}[report_type]
            metrics_for_ai[section] = data[section]
        narrative, meta = ctx.llm.structured(
            "report_narrative", prompts.REPORT_SYSTEM,
            prompts.report_prompt(f"{title_prefix} – {data['label']}", json.dumps(metrics_for_ai, default=str)),
            ReportNarrative, lambda: heuristics.report_narrative(data, title_prefix),
        )
        report = Report(
            report_type=report_type,
            title=f"{title_prefix} – {datetime.fromisoformat(data['period_end'][:-1]):%b %d, %Y}",
            period_start=datetime.fromisoformat(data["period_start"][:-1]),
            period_end=datetime.fromisoformat(data["period_end"][:-1]),
            data=data,
            narrative={**narrative.model_dump(), "ai_provider": "mock (fallback)" if meta.used_fallback else meta.provider},
            generated_by=self.name if ctx.triggered_by != "user" else "Reporting Agent (on demand)",
            generated_by_user_id=ctx.user_id,
        )
        db.add(report)
        db.flush()
        if payload.get("notify", True):
            notify_leadership(db, f"{title_prefix} ready", narrative.headline, type="success", category="report",
                              link=f"#/reports?report={report.id}")
        db.commit()
        return {"summary": f"Generated {report.title}: {narrative.headline}", "report_id": report.id,
                "report_title": report.title, "report_headline": narrative.headline,
                "report_summary": narrative.summary}
