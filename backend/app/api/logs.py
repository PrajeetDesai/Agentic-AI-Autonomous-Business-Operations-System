"""Activity log endpoints: filtered, paginated execution logs and CSV export."""
from __future__ import annotations

import csv
import io
from datetime import timedelta
from typing import Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy import Select, func, or_, select
from sqlalchemy.orm import Session

from app.api.helpers import paginate, split_csv
from app.core.deps import get_db, require_permissions
from app.database.models import ExecutionLog, User
from app.database.session import utcnow
from app.schemas.common import iso
from app.schemas.serializers import log_out
from app.services.log_service import log_user_action

router = APIRouter(prefix="/logs", tags=["logs"])
EXPORT_LIMIT = 5000


def _filtered(actor_type: Optional[str], agent_key: Optional[str], status_filter: Optional[str],
              level: Optional[str], workflow_run_id: Optional[int], search: Optional[str], days: Optional[int]) -> Select:
    stmt = select(ExecutionLog)
    if actor_type:
        stmt = stmt.where(ExecutionLog.actor_type.in_(split_csv(actor_type)))
    if agent_key:
        stmt = stmt.where(ExecutionLog.agent_key == agent_key)
    if status_filter:
        stmt = stmt.where(ExecutionLog.status.in_(split_csv(status_filter)))
    if level:
        stmt = stmt.where(ExecutionLog.level.in_(split_csv(level)))
    if workflow_run_id:
        stmt = stmt.where(ExecutionLog.workflow_run_id == workflow_run_id)
    if search:
        like = f"%{search.strip().lower()}%"
        stmt = stmt.where(or_(func.lower(ExecutionLog.message).like(like), func.lower(ExecutionLog.action).like(like),
                              func.lower(ExecutionLog.actor_name).like(like)))
    if days:
        stmt = stmt.where(ExecutionLog.created_at >= utcnow() - timedelta(days=days))
    return stmt


@router.get("")
def list_logs(
    actor_type: Optional[str] = None,
    agent_key: Optional[str] = None,
    status_filter: Optional[str] = Query(default=None, alias="status"),
    level: Optional[str] = None,
    workflow_run_id: Optional[int] = None,
    search: Optional[str] = Query(default=None, max_length=100),
    days: Optional[int] = Query(default=None, ge=1, le=365),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    _: User = Depends(require_permissions("logs:read")),
    db: Session = Depends(get_db),
) -> dict:
    stmt = _filtered(actor_type, agent_key, status_filter, level, workflow_run_id, search, days)
    rows, total = paginate(db, stmt, page, page_size, (ExecutionLog.created_at.desc(), ExecutionLog.id.desc()))
    return {"items": [log_out(r) for r in rows], "total": total, "page": page, "page_size": page_size}


@router.get("/export")
def export_logs(
    actor_type: Optional[str] = None,
    agent_key: Optional[str] = None,
    status_filter: Optional[str] = Query(default=None, alias="status"),
    level: Optional[str] = None,
    search: Optional[str] = Query(default=None, max_length=100),
    days: Optional[int] = Query(default=None, ge=1, le=365),
    user: User = Depends(require_permissions("logs:read")),
    db: Session = Depends(get_db),
) -> Response:
    stmt = _filtered(actor_type, agent_key, status_filter, level, None, search, days)
    rows = db.scalars(stmt.order_by(ExecutionLog.created_at.desc()).limit(EXPORT_LIMIT))
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["Timestamp (UTC)", "Actor type", "Actor", "Agent", "Action", "Status", "Level", "Message",
                     "Duration (ms)", "Workflow run", "Entity"])
    for log in rows:
        entity = f"{log.entity_type}#{log.entity_id}" if log.entity_type and log.entity_id else (log.entity_type or "")
        writer.writerow([iso(log.created_at), log.actor_type, log.actor_name, log.agent_key or "", log.action,
                         log.status, log.level, log.message,
                         "" if log.duration_ms is None else round(log.duration_ms, 1), log.workflow_run_id or "",
                         entity])
    log_user_action(db, user, "logs.exported", "Exported activity logs as CSV", commit=True)
    filename = f"ai-business-ops-activity-{utcnow():%Y%m%d-%H%M}.csv"
    return Response(out.getvalue().encode("utf-8-sig"), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/facets")
def log_facets(_: User = Depends(require_permissions("logs:read")), db: Session = Depends(get_db)) -> dict:
    agents = sorted(k for k in db.scalars(select(ExecutionLog.agent_key).distinct()) if k)
    actor_types = sorted(k for k in db.scalars(select(ExecutionLog.actor_type).distinct()) if k)
    statuses = sorted(k for k in db.scalars(select(ExecutionLog.status).distinct()) if k)
    return {"agents": agents, "actor_types": actor_types, "statuses": statuses, "levels": ["info", "warning", "error"]}
