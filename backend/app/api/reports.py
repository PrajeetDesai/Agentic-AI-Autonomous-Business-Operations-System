"""Business Reports and monitoring endpoints: live metrics, generated reports, PDF/CSV exports, health checks."""
from __future__ import annotations

import re
from typing import Literal, Optional, cast

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.monitoring_agent import MonitoringAgent
from app.agents.registry import get_agent
from app.api.helpers import get_or_404, paginate, run_agent
from app.core.deps import get_db, require_permissions
from app.database.models import Report, User
from app.database.session import utcnow
from app.schemas.requests import ReportGenerateRequest
from app.schemas.serializers import report_out
from app.services import report_service, settings_service
from app.services.log_service import log_user_action
from app.services.scheduler import scheduler
from app.workflows import engine

router = APIRouter(tags=["reports"])
Period = Literal["daily", "weekly", "monthly"]


def _bounds(period: str):
    try:
        return report_service.period_bounds(period)
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc


def _file_response(data: dict, narrative: Optional[dict], fmt: str, title: str) -> Response:
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:60] or "report"
    if fmt == "csv":
        content = report_service.export_csv(data, narrative).encode("utf-8-sig")
        return Response(content, media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{slug}.csv"'})
    content = report_service.export_pdf(data, narrative, title)
    return Response(content, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{slug}.pdf"'})


# --------------------------------------------------------------------------- live metrics
@router.get("/reports/overview")
def overview(period: Period = "weekly", user: User = Depends(require_permissions("reports:read")),
             db: Session = Depends(get_db)) -> dict:
    data = report_service.build_report_data(db, period)
    if user.role == "employee":  # individual performance rows are visible to leadership only
        data["employees"] = [r for r in data["employees"] if r.get("user_id") == user.id]
    return data


@router.get("/reports/departments")
def departments(period: Period = "weekly", _: User = Depends(require_permissions("reports:read")),
                db: Session = Depends(get_db)) -> list[dict]:
    start, end, _label = _bounds(period)
    return report_service.department_performance(db, start, end)


@router.get("/reports/employees")
def employees(period: Period = "weekly", department_id: Optional[int] = None,
              user: User = Depends(require_permissions("reports:read")), db: Session = Depends(get_db)) -> list[dict]:
    start, end, _label = _bounds(period)
    rows = report_service.employee_performance(db, start, end, department_id)
    if user.role == "employee":  # employees only see their own row
        rows = [r for r in rows if r.get("user_id") == user.id]
    return rows


@router.get("/reports/agents")
def agents(period: Period = "weekly", _: User = Depends(require_permissions("reports:read")),
           db: Session = Depends(get_db)) -> list[dict]:
    start, end, _label = _bounds(period)
    return report_service.agent_performance(db, start, end)


@router.get("/reports/workflows")
def workflows(period: Period = "weekly", _: User = Depends(require_permissions("reports:read")),
              db: Session = Depends(get_db)) -> dict:
    start, end, _label = _bounds(period)
    rows = report_service.workflow_breakdown(db, start, end)
    for row in rows:
        row["last_run_at"] = row["last_run_at"].isoformat() + "Z" if row.get("last_run_at") else None
    return {"summary": report_service.workflow_metrics(db, start, end), "workflows": rows}


@router.get("/reports/export")
def export_live(period: Period = "weekly", format: Literal["pdf", "csv"] = "pdf",
                user: User = Depends(require_permissions("reports:export")), db: Session = Depends(get_db)) -> Response:
    data = report_service.build_report_data(db, period)
    title = f"{period.capitalize()} Business Report - {utcnow():%b %d, %Y}"
    log_user_action(db, user, "report.exported", f"Exported {period} report as {format.upper()}", commit=True)
    return _file_response(data, None, format, title)


# --------------------------------------------------------------------------- generated reports
@router.post("/reports/generate", status_code=status.HTTP_201_CREATED)
def generate(payload: ReportGenerateRequest, user: User = Depends(require_permissions("reports:export")),
             db: Session = Depends(get_db)) -> dict:
    result = run_agent(db, "reporting", {"report_type": payload.report_type}, user)
    report = get_or_404(db, Report, result["report_id"], "Report")
    return {"message": result["summary"], "report": report_out(report)}


@router.get("/reports/saved")
def saved_reports(
    report_type: Optional[str] = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _: User = Depends(require_permissions("reports:read")),
    db: Session = Depends(get_db),
) -> dict:
    stmt = select(Report)
    if report_type:
        stmt = stmt.where(Report.report_type == report_type)
    rows, total = paginate(db, stmt, page, page_size, (Report.created_at.desc(), Report.id.desc()))
    return {"items": [report_out(r, include_data=False) for r in rows], "total": total, "page": page,
            "page_size": page_size}


@router.get("/reports/saved/{report_id}")
def get_saved(report_id: int, _: User = Depends(require_permissions("reports:read")),
              db: Session = Depends(get_db)) -> dict:
    return report_out(get_or_404(db, Report, report_id, "Report"))


@router.get("/reports/saved/{report_id}/export")
def export_saved(report_id: int, format: Literal["pdf", "csv"] = "pdf",
                 user: User = Depends(require_permissions("reports:export")), db: Session = Depends(get_db)) -> Response:
    report = get_or_404(db, Report, report_id, "Report")
    log_user_action(db, user, "report.exported", f"Exported \"{report.title}\" as {format.upper()}",
                    entity_type="report", entity_id=report.id, commit=True)
    return _file_response(report.data or {}, report.narrative or {}, format, report.title)


@router.delete("/reports/saved/{report_id}")
def delete_saved(report_id: int, user: User = Depends(require_permissions("reports:export")),
                 db: Session = Depends(get_db)) -> dict:
    report = get_or_404(db, Report, report_id, "Report")
    title = report.title
    db.delete(report)
    log_user_action(db, user, "report.deleted", f"Deleted report \"{title}\"", entity_type="report",
                    entity_id=report_id)
    db.commit()
    return {"message": f"Report \"{title}\" deleted"}


# --------------------------------------------------------------------------- monitoring
@router.get("/monitoring/status")
def monitoring_status(_: User = Depends(require_permissions("reports:read")), db: Session = Depends(get_db)) -> dict:
    last = settings_service.get_internal(db, "monitoring.last_result") or {}
    live = cast(MonitoringAgent, get_agent("monitoring")).collect(db)
    return {"last_check": last or None, "live_metrics": live, "scheduler": scheduler.status(),
            "due_workflow_work": engine.due_work_count(db)}


@router.post("/monitoring/run")
def monitoring_run(user: User = Depends(require_permissions("agents:control")), db: Session = Depends(get_db)) -> dict:
    return run_agent(db, "monitoring", {}, user)
