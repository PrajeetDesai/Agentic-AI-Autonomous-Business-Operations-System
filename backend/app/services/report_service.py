"""Business metrics, performance reports and PDF/CSV exports."""
from __future__ import annotations

import csv
import io
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from typing import Any, Optional, Sequence

from fpdf import FPDF, FontFace
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.constants import OPEN_TASK_STATUSES
from app.database.models import (
    Agent, Approval, Department, Document, Email, ExecutionLog, Task, User, Workflow, WorkflowRun,
)
from app.database.session import utcnow

PERIOD_DAYS = {"daily": 1, "weekly": 7, "monthly": 30}


def period_bounds(period: str, end: Optional[datetime] = None) -> tuple[datetime, datetime, str]:
    if period not in PERIOD_DAYS:
        raise ValueError("period must be one of: daily, weekly, monthly")
    end = end or utcnow()
    start = end - timedelta(days=PERIOD_DAYS[period])
    if period == "daily":
        label = f"Daily report – {end:%b %d, %Y}"
    else:
        label = f"{period.capitalize()} report – {start:%b %d} to {end:%b %d, %Y}"
    return start, end, label


def _hours(a: Optional[datetime], b: Optional[datetime]) -> Optional[float]:
    if a is None or b is None:
        return None
    return (b - a).total_seconds() / 3600


def _avg(values: Sequence[Optional[float]]) -> Optional[float]:
    present = [v for v in values if v is not None]
    return round(sum(present) / len(present), 1) if present else None


def _pct(part: int, whole: int) -> float:
    return round(part / whole * 100, 1) if whole else 0.0


# --------------------------------------------------------------------------- section metrics
def task_metrics(db: Session, start: datetime, end: datetime) -> dict[str, Any]:
    now = utcnow()
    tasks = list(db.scalars(select(Task)))
    created = [t for t in tasks if start <= t.created_at <= end]
    completed = [t for t in tasks if t.completed_at and start <= t.completed_at <= end]
    open_tasks = [t for t in tasks if t.status in OPEN_TASK_STATUSES]
    overdue = [t for t in open_tasks if t.due_date and t.due_date < now]
    with_due = [t for t in completed if t.due_date]
    on_time = [t for t in with_due if t.completed_at and t.due_date and t.completed_at <= t.due_date]
    return {
        "created": len(created),
        "completed": len(completed),
        "open": len(open_tasks),
        "overdue": len(overdue),
        "unassigned": sum(1 for t in open_tasks if t.assignee_id is None),
        "escalated": sum(1 for t in open_tasks if t.escalated),
        "completion_rate": _pct(len(completed), len(completed) + len(open_tasks)),
        "on_time_rate": _pct(len(on_time), len(with_due)) if with_due else None,
        "avg_completion_hours": _avg([_hours(t.created_at, t.completed_at) for t in completed]),
        "avg_priority_score": _avg([t.priority_score for t in open_tasks]),
        "by_status": dict(Counter(t.status for t in tasks if t.status != "cancelled")),
        "by_priority": dict(Counter(t.priority for t in open_tasks)),
        "by_source": dict(Counter(t.source for t in created)),
    }


def email_metrics(db: Session, start: datetime, end: datetime) -> dict[str, Any]:
    emails = list(db.scalars(select(Email).where(Email.received_at >= start - timedelta(days=60))))
    received = [e for e in emails if start <= e.received_at <= end]
    processed = [e for e in emails if e.processed_at and start <= e.processed_at <= end]
    return {
        "received": len(received),
        "processed": len(processed),
        "urgent": sum(1 for e in processed if e.is_urgent),
        "pending": db.scalar(select(func.count(Email.id)).where(Email.status == "new")) or 0,
        "tasks_created": sum(e.tasks_created or 0 for e in processed),
        "by_category": dict(Counter(e.category for e in processed if e.category)),
        "by_sentiment": dict(Counter(e.sentiment for e in processed if e.sentiment)),
    }


def document_metrics(db: Session, start: datetime, end: datetime) -> dict[str, Any]:
    docs = list(db.scalars(select(Document)))
    uploaded = [d for d in docs if start <= d.created_at <= end]
    processed = [d for d in docs if d.processed_at and start <= d.processed_at <= end]
    return {
        "uploaded": len(uploaded),
        "processed": len(processed),
        "failed": sum(1 for d in uploaded if d.status == "failed"),
        "pending": sum(1 for d in docs if d.status == "uploaded"),
        "tasks_created": sum(d.tasks_created or 0 for d in processed),
        "by_type": dict(Counter(d.doc_type for d in processed if d.doc_type)),
    }


def workflow_metrics(db: Session, start: datetime, end: datetime) -> dict[str, Any]:
    runs = list(db.scalars(select(WorkflowRun).where(WorkflowRun.created_at >= start, WorkflowRun.created_at <= end)))
    status_counts = Counter(r.status for r in runs)
    finished = status_counts["completed"] + status_counts["failed"]
    return {
        "total_runs": len(runs),
        "completed": status_counts["completed"],
        "failed": status_counts["failed"],
        "cancelled": status_counts["cancelled"],
        "active": sum(status_counts[s] for s in ("pending", "running", "waiting_approval", "paused", "retrying")),
        "success_rate": _pct(status_counts["completed"], finished) if finished else None,
        "avg_duration_ms": _avg([r.duration_ms for r in runs if r.duration_ms is not None]),
        "retries": sum(r.total_retries or 0 for r in runs),
        "by_status": dict(status_counts),
    }


def workflow_breakdown(db: Session, start: datetime, end: datetime) -> list[dict[str, Any]]:
    rows = []
    for wf in db.scalars(select(Workflow).order_by(Workflow.name)):
        runs = [r for r in wf.runs if start <= r.created_at <= end]
        counts = Counter(r.status for r in runs)
        finished = counts["completed"] + counts["failed"]
        rows.append({
            "workflow_id": wf.id, "name": wf.name, "is_active": wf.is_active, "trigger_type": wf.trigger_type,
            "runs": len(runs), "completed": counts["completed"], "failed": counts["failed"],
            "waiting_approval": counts["waiting_approval"],
            "success_rate": _pct(counts["completed"], finished) if finished else None,
            "avg_duration_ms": _avg([r.duration_ms for r in runs if r.duration_ms is not None]),
            "last_run_at": max((r.created_at for r in wf.runs), default=None),
        })
    return rows


def approval_metrics(db: Session, start: datetime, end: datetime) -> dict[str, Any]:
    approvals = list(db.scalars(select(Approval).where(Approval.created_at >= start, Approval.created_at <= end)))
    counts = Counter(a.status for a in approvals)
    return {
        "requested": len(approvals),
        "approved": counts["approved"],
        "rejected": counts["rejected"],
        "pending": db.scalar(select(func.count(Approval.id)).where(Approval.status == "pending")) or 0,
        "avg_decision_hours": _avg([_hours(a.created_at, a.decided_at) for a in approvals if a.decided_at]),
    }


def department_performance(db: Session, start: datetime, end: datetime) -> list[dict[str, Any]]:
    now = utcnow()
    tasks_by_dept: dict[Optional[int], list[Task]] = defaultdict(list)
    for task in db.scalars(select(Task)):
        tasks_by_dept[task.department_id].append(task)
    members = dict(db.execute(select(User.department_id, func.count(User.id)).where(User.is_active.is_(True))
                              .group_by(User.department_id)).all())
    rows = []
    for dept in db.scalars(select(Department).order_by(Department.name)):
        tasks = tasks_by_dept.get(dept.id, [])
        open_tasks = [t for t in tasks if t.status in OPEN_TASK_STATUSES]
        completed = [t for t in tasks if t.completed_at and start <= t.completed_at <= end]
        overdue = [t for t in open_tasks if t.due_date and t.due_date < now]
        rows.append({
            "department_id": dept.id, "name": dept.name, "members": members.get(dept.id, 0),
            "created": sum(1 for t in tasks if start <= t.created_at <= end),
            "open": len(open_tasks), "completed": len(completed), "overdue": len(overdue),
            "completion_rate": _pct(len(completed), len(completed) + len(open_tasks)),
            "avg_priority_score": _avg([t.priority_score for t in open_tasks]),
            "avg_completion_hours": _avg([_hours(t.created_at, t.completed_at) for t in completed]),
        })
    return rows


def employee_performance(db: Session, start: datetime, end: datetime,
                         department_id: Optional[int] = None) -> list[dict[str, Any]]:
    now = utcnow()
    by_user: dict[int, list[Task]] = defaultdict(list)
    for task in db.scalars(select(Task).where(Task.assignee_id.is_not(None))):
        if task.assignee_id is not None:
            by_user[task.assignee_id].append(task)
    stmt = select(User).where(User.is_active.is_(True), User.role.in_(("employee", "manager"))).order_by(User.full_name)
    if department_id:
        stmt = stmt.where(User.department_id == department_id)
    rows = []
    for user in db.scalars(stmt):
        tasks = by_user.get(user.id, [])
        open_tasks = [t for t in tasks if t.status in OPEN_TASK_STATUSES]
        completed = [t for t in tasks if t.completed_at and start <= t.completed_at <= end]
        with_due = [t for t in completed if t.due_date]
        rows.append({
            "user_id": user.id, "name": user.full_name, "role": user.role,
            "department": user.department.name if user.department else None,
            "open": len(open_tasks), "completed": len(completed),
            "overdue": sum(1 for t in open_tasks if t.due_date and t.due_date < now),
            "on_time_rate": _pct(sum(1 for t in with_due if t.completed_at and t.due_date and t.completed_at <= t.due_date),
                                 len(with_due))
            if with_due else None,
            "avg_completion_hours": _avg([_hours(t.created_at, t.completed_at) for t in completed]),
            "workload_score": round(sum({"low": 0.5, "medium": 1, "high": 2, "critical": 3}.get(t.priority, 1)
                                        for t in open_tasks), 1),
        })
    return rows


def agent_performance(db: Session, start: datetime, end: datetime) -> list[dict[str, Any]]:
    logs = db.execute(select(ExecutionLog.agent_key, ExecutionLog.status, func.count(ExecutionLog.id),
                             func.avg(ExecutionLog.duration_ms))
                      .where(ExecutionLog.actor_type == "agent", ExecutionLog.created_at >= start,
                             ExecutionLog.created_at <= end, ExecutionLog.status.in_(("success", "failed")))
                      .group_by(ExecutionLog.agent_key, ExecutionLog.status)).all()
    period: dict[str, dict[str, Any]] = defaultdict(lambda: {"success": 0, "failed": 0, "avg_ms": []})
    for key, status, count, avg_ms in logs:
        if key is None:
            continue
        period[key][status] = count
        if avg_ms is not None:
            period[key]["avg_ms"].append(avg_ms)
    rows = []
    for agent in db.scalars(select(Agent).order_by(Agent.id)):
        stats = period[agent.key]
        runs = stats["success"] + stats["failed"]
        rows.append({
            "key": agent.key, "name": agent.name, "status": agent.status, "enabled": agent.enabled,
            "runs_in_period": runs, "failures_in_period": stats["failed"],
            "success_rate": _pct(stats["success"], runs) if runs else None,
            "avg_processing_ms": round(sum(stats["avg_ms"]) / len(stats["avg_ms"]), 1) if stats["avg_ms"] else None,
            "lifetime_runs": agent.total_runs, "lifetime_avg_ms": round(agent.avg_processing_ms or 0, 1),
        })
    return rows


def daily_trend(db: Session, days: int = 14, end: Optional[datetime] = None) -> dict[str, list]:
    end = end or utcnow()
    start_day = (end - timedelta(days=days - 1)).date()
    labels = [(start_day + timedelta(days=i)) for i in range(days)]
    created, completed, emails = Counter(), Counter(), Counter()
    since = datetime.combine(start_day, datetime.min.time())
    for (ts,) in db.execute(select(Task.created_at).where(Task.created_at >= since)):
        created[ts.date()] += 1
    for (ts,) in db.execute(select(Task.completed_at).where(Task.completed_at >= since)):
        if ts is not None:
            completed[ts.date()] += 1
    for (ts,) in db.execute(select(Email.received_at).where(Email.received_at >= since)):
        emails[ts.date()] += 1
    return {
        "labels": [d.strftime("%b %d") for d in labels],
        "created": [created[d] for d in labels],
        "completed": [completed[d] for d in labels],
        "emails": [emails[d] for d in labels],
    }


def build_report_data(db: Session, period: str, end: Optional[datetime] = None) -> dict[str, Any]:
    start, end, label = period_bounds(period, end)
    departments = department_performance(db, start, end)
    top = max(departments, key=lambda d: d["completed"], default=None)
    return {
        "period": period,
        "label": label,
        "period_start": start.isoformat() + "Z",
        "period_end": end.isoformat() + "Z",
        "generated_at": utcnow().isoformat() + "Z",
        "tasks": task_metrics(db, start, end),
        "emails": email_metrics(db, start, end),
        "documents": document_metrics(db, start, end),
        "workflows": workflow_metrics(db, start, end),
        "approvals": approval_metrics(db, start, end),
        "departments": departments,
        "employees": employee_performance(db, start, end),
        "agents": agent_performance(db, start, end),
        "workflow_breakdown": [{**w, "last_run_at": w["last_run_at"].isoformat() + "Z" if w["last_run_at"] else None}
                               for w in workflow_breakdown(db, start, end)],
        "trend": daily_trend(db, max(7, PERIOD_DAYS[period]) if period != "monthly" else 30, end),
        "top_department": {"name": top["name"], "completed": top["completed"]} if top and top["completed"] else None,
    }


# --------------------------------------------------------------------------- exports
def export_csv(data: dict[str, Any], narrative: Optional[dict[str, Any]] = None) -> str:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["AI Business Ops Report", data.get("label", "")])
    writer.writerow(["Generated at", data.get("generated_at", "")])
    if narrative:
        writer.writerow([])
        writer.writerow(["Headline", narrative.get("headline", "")])
        writer.writerow(["Summary", narrative.get("summary", "")])
    for section in ("tasks", "emails", "documents", "workflows", "approvals"):
        writer.writerow([])
        writer.writerow([section.upper()])
        writer.writerow(["Metric", "Value"])
        for key, value in data.get(section, {}).items():
            if isinstance(value, dict):
                value = "; ".join(f"{k}: {v}" for k, v in value.items())
            writer.writerow([key.replace("_", " "), value])
    tables = [("DEPARTMENT PERFORMANCE", data.get("departments", [])),
              ("EMPLOYEE TASK PERFORMANCE", data.get("employees", [])),
              ("AGENT PERFORMANCE", data.get("agents", [])),
              ("WORKFLOW STATISTICS", data.get("workflow_breakdown", []))]
    for title, rows in tables:
        writer.writerow([])
        writer.writerow([title])
        if rows:
            headers = [k for k in rows[0].keys() if not k.endswith("_id")]
            writer.writerow([h.replace("_", " ") for h in headers])
            for row in rows:
                writer.writerow(["" if row.get(h) is None else row.get(h) for h in headers])
    return out.getvalue()


_PDF_REPLACEMENTS = {"–": "-", "—": "-", "…": "...", "“": '"', "”": '"', "’": "'", "‘": "'", "•": "-",
                     "₹": "INR ", "€": "EUR ", "✓": "v", "→": "->"}


def _pdf_text(value: Any) -> str:
    text = "" if value is None else str(value)
    for src, dst in _PDF_REPLACEMENTS.items():
        text = text.replace(src, dst)
    return text.encode("latin-1", "replace").decode("latin-1")


class _ReportPDF(FPDF):
    def header(self) -> None:
        self.set_font("Helvetica", "B", 10)
        self.set_text_color(79, 70, 229)
        self.cell(0, 8, "Agentic AI Autonomous Business Operations System", new_x="LMARGIN", new_y="NEXT")
        self.set_draw_color(226, 232, 240)
        self.line(self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y())
        self.ln(3)
        self.set_text_color(15, 23, 42)

    def footer(self) -> None:
        self.set_y(-12)
        self.set_font("Helvetica", "", 8)
        self.set_text_color(100, 116, 139)
        self.cell(0, 8, f"Page {self.page_no()}", align="C")


_TABLE_HEADINGS = FontFace(emphasis="BOLD", color=(15, 23, 42), fill_color=(241, 245, 249))


def _pdf_table(pdf: FPDF, headers: list[str], rows: list[list[Any]]) -> None:
    pdf.set_font("Helvetica", "", 8)
    with pdf.table(text_align="LEFT", line_height=5, borders_layout="SINGLE_TOP_LINE",
                   headings_style=_TABLE_HEADINGS) as table:
        head = table.row()
        for h in headers:
            head.cell(_pdf_text(h))
        for row in rows:
            r = table.row()
            for value in row:
                r.cell(_pdf_text("-" if value is None else value))
    pdf.ln(4)


def export_pdf(data: dict[str, Any], narrative: Optional[dict[str, Any]] = None, title: Optional[str] = None) -> bytes:
    pdf = _ReportPDF(orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 16)
    pdf.multi_cell(0, 8, _pdf_text(title or data.get("label", "Business Report")), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9)
    pdf.set_text_color(100, 116, 139)
    pdf.cell(0, 6, _pdf_text(f"Generated {data.get('generated_at', '')}"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(15, 23, 42)
    pdf.ln(2)

    def heading(text: str) -> None:
        pdf.set_font("Helvetica", "B", 12)
        pdf.cell(0, 8, _pdf_text(text), new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 9)

    if narrative:
        heading("Executive summary")
        pdf.set_font("Helvetica", "B", 10)
        pdf.multi_cell(0, 5, _pdf_text(narrative.get("headline", "")), new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 9)
        pdf.multi_cell(0, 5, _pdf_text(narrative.get("summary", "")), new_x="LMARGIN", new_y="NEXT")
        for label in ("highlights", "risks", "recommendations"):
            items = narrative.get(label) or []
            if items:
                pdf.ln(1)
                pdf.set_font("Helvetica", "B", 9)
                pdf.cell(0, 5, _pdf_text(label.capitalize()), new_x="LMARGIN", new_y="NEXT")
                pdf.set_font("Helvetica", "", 9)
                for item in items:
                    pdf.multi_cell(0, 5, _pdf_text(f"- {item}"), new_x="LMARGIN", new_y="NEXT")
        pdf.ln(3)

    heading("Key metrics")
    t, e, d, w, a = (data.get(k, {}) for k in ("tasks", "emails", "documents", "workflows", "approvals"))
    _pdf_table(pdf, ["Area", "Metric", "Value"], [
        ["Tasks", "Created / Completed", f"{t.get('created', 0)} / {t.get('completed', 0)}"],
        ["Tasks", "Open / Overdue / Unassigned", f"{t.get('open', 0)} / {t.get('overdue', 0)} / {t.get('unassigned', 0)}"],
        ["Tasks", "Completion rate", f"{t.get('completion_rate', 0)}%"],
        ["Tasks", "Avg completion (hours)", t.get("avg_completion_hours")],
        ["Emails", "Received / Processed / Urgent", f"{e.get('received', 0)} / {e.get('processed', 0)} / {e.get('urgent', 0)}"],
        ["Documents", "Uploaded / Processed", f"{d.get('uploaded', 0)} / {d.get('processed', 0)}"],
        ["Workflows", "Runs / Completed / Failed", f"{w.get('total_runs', 0)} / {w.get('completed', 0)} / {w.get('failed', 0)}"],
        ["Approvals", "Approved / Rejected / Pending", f"{a.get('approved', 0)} / {a.get('rejected', 0)} / {a.get('pending', 0)}"],
    ])

    heading("Department performance")
    _pdf_table(pdf, ["Department", "Open", "Completed", "Overdue", "Completion %", "Avg hrs"],
               [[r["name"], r["open"], r["completed"], r["overdue"], r["completion_rate"], r["avg_completion_hours"]]
                for r in data.get("departments", [])])
    heading("Employee task performance")
    _pdf_table(pdf, ["Employee", "Department", "Open", "Completed", "Overdue", "On-time %"],
               [[r["name"], r["department"], r["open"], r["completed"], r["overdue"], r["on_time_rate"]]
                for r in data.get("employees", [])])
    heading("Agent performance")
    _pdf_table(pdf, ["Agent", "Status", "Runs", "Failures", "Success %", "Avg ms"],
               [[r["name"], r["status"], r["runs_in_period"], r["failures_in_period"], r["success_rate"],
                 r["avg_processing_ms"]] for r in data.get("agents", [])])
    heading("Workflow statistics")
    _pdf_table(pdf, ["Workflow", "Runs", "Completed", "Failed", "Success %", "Avg ms"],
               [[r["name"], r["runs"], r["completed"], r["failed"], r["success_rate"], r["avg_duration_ms"]]
                for r in data.get("workflow_breakdown", [])])
    return bytes(pdf.output())
