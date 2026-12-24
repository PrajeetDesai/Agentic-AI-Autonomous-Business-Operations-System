"""Workflow Automation endpoints: definitions, step catalog, manual runs and run control."""
from __future__ import annotations

import re
from collections import Counter
from datetime import timedelta
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.helpers import get_or_404, paginate, split_csv
from app.core.constants import ACTIVE_RUN_STATUSES
from app.core.deps import get_db, require_permissions
from app.database.models import User, Workflow, WorkflowRun
from app.database.session import utcnow
from app.schemas.requests import WorkflowIn, WorkflowRunRequest
from app.schemas.serializers import workflow_out, workflow_run_out
from app.services.log_service import log_user_action
from app.workflows import engine
from app.workflows.conditions import OPERATORS, validate_conditions
from app.workflows.steps import EVENTS, STEP_TYPES

router = APIRouter(prefix="/workflows", tags=["workflows"])


# --------------------------------------------------------------------------- helpers
def _stats_for(db: Session, workflow_ids: list[int]) -> dict[int, dict[str, Any]]:
    rows = db.execute(select(WorkflowRun.workflow_id, WorkflowRun.status, func.count(WorkflowRun.id),
                             func.avg(WorkflowRun.duration_ms))
                      .where(WorkflowRun.workflow_id.in_(workflow_ids))
                      .group_by(WorkflowRun.workflow_id, WorkflowRun.status)).all()
    stats: dict[int, dict[str, Any]] = {wid: {"total_runs": 0, "by_status": {}, "avg_duration_ms": None}
                                        for wid in workflow_ids}
    durations: dict[int, list[tuple[float, int]]] = {}
    for wid, run_status, count, avg in rows:
        s = stats[wid]
        s["total_runs"] += count
        s["by_status"][run_status] = count
        if avg is not None and run_status == "completed":
            durations.setdefault(wid, []).append((avg, count))
    for wid, s in stats.items():
        done = s["by_status"].get("completed", 0)
        failed = s["by_status"].get("failed", 0)
        s["success_rate"] = round(done / (done + failed) * 100, 1) if done + failed else None
        s["active_runs"] = sum(s["by_status"].get(st, 0) for st in ACTIVE_RUN_STATUSES)
        if wid in durations:
            total = sum(c for _, c in durations[wid])
            s["avg_duration_ms"] = round(sum(a * c for a, c in durations[wid]) / total, 1)
    return stats


def _validate_params(step_type, params: dict[str, Any]) -> dict[str, Any]:
    known = {p["name"]: p for p in step_type.params}
    cleaned: dict[str, Any] = {}
    for name, value in (params or {}).items():
        spec = known.get(name)
        if spec is None:
            raise ValueError(f"Step '{step_type.key}' has no parameter '{name}'")
        if spec["type"] == "number" and value not in (None, ""):
            try:
                value = float(value)
                value = int(value) if value.is_integer() else value
            except (TypeError, ValueError):
                raise ValueError(f"Parameter '{name}' must be a number") from None
            if value < 0:
                raise ValueError(f"Parameter '{name}' cannot be negative")
        elif spec["type"] == "boolean":
            value = value in (True, "true", "1", 1, "on")
        elif spec["type"] == "select":
            if value not in spec.get("options", []):
                raise ValueError(f"Parameter '{name}' must be one of: {', '.join(spec.get('options', []))}")
        else:
            value = str(value or "")[:4000]
        cleaned[name] = value
    return cleaned


def _normalize(payload: WorkflowIn) -> dict[str, Any]:
    if payload.trigger_type == "event" and payload.trigger_event not in EVENTS:
        raise ValueError(f"Unknown trigger event '{payload.trigger_event}'. Choose one of: {', '.join(EVENTS)}")
    conditions = validate_conditions(payload.conditions)
    steps, seen = [], set()
    for index, step in enumerate(payload.steps):
        step_type = STEP_TYPES.get(step.type)
        if step_type is None:
            raise ValueError(f"Step {index + 1}: unknown step type '{step.type}'")
        step_id = re.sub(r"[^a-z0-9_]", "_", (step.id or f"step_{index + 1}").lower())[:40]
        if step_id in seen:
            step_id = f"{step_id}_{index + 1}"
        seen.add(step_id)
        entry: dict[str, Any] = {"id": step_id, "type": step.type, "name": (step.name or step_type.label).strip(),
                                 "params": _validate_params(step_type, step.params), "enabled": step.enabled}
        if step.condition:
            entry["condition"] = validate_conditions([step.condition])[0]
        if step.requires_approval and not step_type.sensitive:
            entry["requires_approval"] = True
        if step_type.sensitive or step.requires_approval:
            entry["on_reject"] = step.on_reject
        steps.append(entry)
    return {
        "name": payload.name.strip(), "description": (payload.description or "").strip(),
        "is_active": payload.is_active, "trigger_type": payload.trigger_type,
        "trigger_event": payload.trigger_event if payload.trigger_type == "event" else None,
        "schedule_interval_minutes": payload.schedule_interval_minutes if payload.trigger_type == "schedule" else None,
        "condition_match": payload.condition_match, "conditions": conditions, "steps": steps,
        "max_retries": payload.max_retries, "retry_delay_seconds": payload.retry_delay_seconds,
    }


def _get_run(db: Session, run_id: int) -> WorkflowRun:
    return get_or_404(db, WorkflowRun, run_id, "Workflow run")


def _run_control(action, db: Session, run_id: int, user: User) -> dict:
    run = _get_run(db, run_id)
    try:
        run = action(db, run, user)
    except engine.WorkflowError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    db.refresh(run)
    return workflow_run_out(run, include_context=True)


# --------------------------------------------------------------------------- definitions
@router.get("")
def list_workflows(_: User = Depends(require_permissions("workflows:read")), db: Session = Depends(get_db)) -> list[dict]:
    workflows = list(db.scalars(select(Workflow).order_by(Workflow.is_builtin.desc(), Workflow.name)))
    stats = _stats_for(db, [w.id for w in workflows])
    return [workflow_out(w, stats[w.id]) for w in workflows]


@router.get("/catalog")
def catalog(_: User = Depends(require_permissions("workflows:read"))) -> dict:
    return {"step_types": [s.as_dict() for s in STEP_TYPES.values()],
            "events": [{"key": k, **v} for k, v in EVENTS.items()],
            "operators": [{"key": k, "label": v} for k, v in OPERATORS.items()]}


@router.get("/stats")
def workflow_stats(_: User = Depends(require_permissions("workflows:read")), db: Session = Depends(get_db)) -> dict:
    since = utcnow() - timedelta(days=7)
    runs = list(db.scalars(select(WorkflowRun).where(WorkflowRun.created_at >= since)))
    counts = Counter(r.status for r in runs)
    finished = counts["completed"] + counts["failed"]
    durations = [r.duration_ms for r in runs if r.status == "completed" and r.duration_ms is not None]
    return {
        "workflows": db.scalar(select(func.count(Workflow.id))) or 0,
        "active_workflows": db.scalar(select(func.count(Workflow.id)).where(Workflow.is_active.is_(True))) or 0,
        "runs_7d": len(runs),
        "by_status": dict(counts),
        "success_rate": round(counts["completed"] / finished * 100, 1) if finished else None,
        "avg_duration_ms": round(sum(durations) / len(durations), 1) if durations else None,
        "active_runs": engine.active_run_count(db),
        "waiting_approval": counts["waiting_approval"],
        "failed_7d": counts["failed"],
    }


@router.get("/runs")
def list_runs(
    workflow_id: Optional[int] = None,
    status_filter: Optional[str] = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    _: User = Depends(require_permissions("workflows:read")),
    db: Session = Depends(get_db),
) -> dict:
    stmt = select(WorkflowRun)
    if workflow_id:
        stmt = stmt.where(WorkflowRun.workflow_id == workflow_id)
    if status_filter:
        stmt = stmt.where(WorkflowRun.status.in_(split_csv(status_filter)))
    rows, total = paginate(db, stmt, page, page_size, (WorkflowRun.created_at.desc(), WorkflowRun.id.desc()))
    return {"items": [workflow_run_out(r) for r in rows], "total": total, "page": page, "page_size": page_size}


@router.get("/runs/{run_id}")
def get_run(run_id: int, _: User = Depends(require_permissions("workflows:read")), db: Session = Depends(get_db)) -> dict:
    return workflow_run_out(_get_run(db, run_id), include_context=True)


@router.post("/runs/{run_id}/pause")
def pause_run(run_id: int, user: User = Depends(require_permissions("workflows:execute")),
              db: Session = Depends(get_db)) -> dict:
    return _run_control(engine.pause_run, db, run_id, user)


@router.post("/runs/{run_id}/resume")
def resume_run(run_id: int, user: User = Depends(require_permissions("workflows:execute")),
               db: Session = Depends(get_db)) -> dict:
    return _run_control(engine.resume_run, db, run_id, user)


@router.post("/runs/{run_id}/cancel")
def cancel_run(run_id: int, user: User = Depends(require_permissions("workflows:execute")),
               db: Session = Depends(get_db)) -> dict:
    return _run_control(engine.cancel_run, db, run_id, user)


@router.post("/runs/{run_id}/retry")
def retry_run(run_id: int, user: User = Depends(require_permissions("workflows:execute")),
              db: Session = Depends(get_db)) -> dict:
    return _run_control(engine.retry_run, db, run_id, user)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_workflow(payload: WorkflowIn, user: User = Depends(require_permissions("workflows:manage")),
                    db: Session = Depends(get_db)) -> dict:
    try:
        values = _normalize(payload)
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    workflow = Workflow(**values, is_builtin=False, created_by_id=user.id)
    if workflow.trigger_type == "schedule" and workflow.schedule_interval_minutes:
        workflow.next_run_at = utcnow() + timedelta(minutes=workflow.schedule_interval_minutes)
    db.add(workflow)
    db.flush()
    log_user_action(db, user, "workflow.created", f"Created workflow \"{workflow.name}\"", entity_type="workflow",
                    entity_id=workflow.id)
    db.commit()
    return workflow_out(workflow, _stats_for(db, [workflow.id])[workflow.id])


@router.get("/{workflow_id}")
def get_workflow(workflow_id: int, _: User = Depends(require_permissions("workflows:read")),
                 db: Session = Depends(get_db)) -> dict:
    workflow = get_or_404(db, Workflow, workflow_id, "Workflow")
    data = workflow_out(workflow, _stats_for(db, [workflow.id])[workflow.id])
    recent = db.scalars(select(WorkflowRun).where(WorkflowRun.workflow_id == workflow.id)
                        .order_by(WorkflowRun.created_at.desc()).limit(10))
    data["recent_runs"] = [workflow_run_out(r) for r in recent]
    return data


@router.put("/{workflow_id}")
def update_workflow(workflow_id: int, payload: WorkflowIn, user: User = Depends(require_permissions("workflows:manage")),
                    db: Session = Depends(get_db)) -> dict:
    workflow = get_or_404(db, Workflow, workflow_id, "Workflow")
    try:
        values = _normalize(payload)
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    schedule_changed = (values["trigger_type"] != workflow.trigger_type or
                        values["schedule_interval_minutes"] != workflow.schedule_interval_minutes)
    for field, value in values.items():
        setattr(workflow, field, value)
    if workflow.trigger_type == "schedule":
        if workflow.schedule_interval_minutes and (schedule_changed or workflow.next_run_at is None):
            workflow.next_run_at = utcnow() + timedelta(minutes=workflow.schedule_interval_minutes)
    else:
        workflow.next_run_at = None
    log_user_action(db, user, "workflow.updated", f"Updated workflow \"{workflow.name}\"", entity_type="workflow",
                    entity_id=workflow.id)
    db.commit()
    return workflow_out(workflow, _stats_for(db, [workflow.id])[workflow.id])


@router.delete("/{workflow_id}")
def delete_workflow(workflow_id: int, user: User = Depends(require_permissions("workflows:manage")),
                    db: Session = Depends(get_db)) -> dict:
    workflow = get_or_404(db, Workflow, workflow_id, "Workflow")
    if workflow.is_builtin:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Built-in workflows cannot be deleted; deactivate them instead")
    active = db.scalar(select(func.count(WorkflowRun.id)).where(WorkflowRun.workflow_id == workflow.id,
                                                                WorkflowRun.status.in_(ACTIVE_RUN_STATUSES)))
    if active:
        raise HTTPException(status.HTTP_409_CONFLICT, "Cancel the workflow's active runs before deleting it")
    name = workflow.name
    db.delete(workflow)
    log_user_action(db, user, "workflow.deleted", f"Deleted workflow \"{name}\"", entity_type="workflow",
                    entity_id=workflow_id)
    db.commit()
    return {"message": f"Workflow \"{name}\" deleted"}


@router.post("/{workflow_id}/toggle")
def toggle_workflow(workflow_id: int, user: User = Depends(require_permissions("workflows:manage")),
                    db: Session = Depends(get_db)) -> dict:
    workflow = get_or_404(db, Workflow, workflow_id, "Workflow")
    workflow.is_active = not workflow.is_active
    if workflow.is_active and workflow.trigger_type == "schedule" and workflow.schedule_interval_minutes:
        workflow.next_run_at = utcnow() + timedelta(minutes=workflow.schedule_interval_minutes)
    state = "activated" if workflow.is_active else "deactivated"
    log_user_action(db, user, f"workflow.{state}", f"{state.capitalize()} workflow \"{workflow.name}\"",
                    entity_type="workflow", entity_id=workflow.id)
    db.commit()
    return workflow_out(workflow, _stats_for(db, [workflow.id])[workflow.id])


@router.post("/{workflow_id}/run", status_code=status.HTTP_202_ACCEPTED)
def run_workflow(workflow_id: int, payload: WorkflowRunRequest,
                 user: User = Depends(require_permissions("workflows:execute")), db: Session = Depends(get_db)) -> dict:
    workflow = get_or_404(db, Workflow, workflow_id, "Workflow")
    active = db.scalar(select(WorkflowRun.id).where(WorkflowRun.workflow_id == workflow.id,
                                                    WorkflowRun.trigger_source.in_(("manual", "schedule")),
                                                    WorkflowRun.status.in_(("pending", "running", "retrying"))))
    if active:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Run #{active} of '{workflow.name}' is still in progress")
    context = {k: v for k, v in (payload.context or {}).items() if isinstance(k, str) and len(k) <= 60}
    run = engine.start_workflow(db, workflow, "manual", {"trigger": {"event": "manual"}, **context}, user)
    return {"message": f"Run #{run.id} of '{workflow.name}' started", "run": workflow_run_out(run, include_context=True)}
