"""Workflow execution engine.

Runs execute step by step. Between steps the engine re-reads the run so pause/cancel requests
take effect. Sensitive steps create an approval and park the run in ``waiting_approval`` until a
human decides. Failed steps are retried with exponential backoff up to ``max_retries``.
"""
from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.base import AgentContext
from app.core.config import settings
from app.core.constants import ACTIVE_RUN_STATUSES, TERMINAL_RUN_STATUSES
from app.database.models import Approval, User, Workflow, WorkflowRun
from app.database.session import SessionLocal, utcnow
from app.schemas.common import iso
from app.services import approval_service
from app.services.log_service import log_event, log_user_action
from app.services.notification_service import notify_leadership
from app.workflows.conditions import conditions_match
from app.workflows.steps import STEP_TYPES, StepContext

logger = logging.getLogger("opspilot.workflows")

_executor = ThreadPoolExecutor(max_workers=max(1, settings.WORKFLOW_WORKERS), thread_name_prefix="opspilot-wf")
_inflight: set[int] = set()
_inflight_lock = threading.Lock()


class WorkflowError(ValueError):
    pass


# --------------------------------------------------------------------------- run creation & dispatch
def create_run(db: Session, workflow: Workflow, trigger_source: str, context: Optional[dict[str, Any]] = None,
               user_id: Optional[int] = None) -> WorkflowRun:
    run = WorkflowRun(workflow_id=workflow.id, status="pending", trigger_source=trigger_source,
                      context=dict(context or {}), triggered_by_id=user_id, step_results=[])
    db.add(run)
    workflow.last_run_at = utcnow()
    db.flush()
    run.workflow = workflow
    log_event(db, action="workflow.run_created", message=f"Run #{run.id} of '{workflow.name}' queued ({trigger_source})",
              actor_type="workflow", actor_name=workflow.name, workflow_run_id=run.id, user_id=user_id,
              entity_type="workflow", entity_id=workflow.id)
    return run


def dispatch(run_id: int, background: Optional[bool] = None) -> None:
    background = settings.WORKFLOW_ASYNC if background is None else background
    if background:
        _executor.submit(_execute_safely, run_id)
    else:
        _execute_safely(run_id)


def _execute_safely(run_id: int) -> None:
    from app.agents.base import AgentDisabledError, AgentError
    from app.agents.registry import get_agent

    with _inflight_lock:
        if run_id in _inflight:
            return
        _inflight.add(run_id)
    try:
        with SessionLocal() as db:
            try:
                get_agent("workflow").run(db, {"action": "execute_run", "run_id": run_id},
                                          AgentContext(triggered_by="workflow_engine"))
            except AgentDisabledError:
                run = db.get(WorkflowRun, run_id)
                if run is not None and run.status == "pending":
                    run.error = "Queued: the Workflow Agent is paused. The run starts when it is enabled."
                    db.commit()
            except AgentError as exc:
                run = db.get(WorkflowRun, run_id)
                if run is not None and run.status == "running":
                    _fail(db, run, f"Engine error: {exc}")
    except Exception:  # pragma: no cover - last-resort guard for background threads
        logger.exception("Workflow run %s crashed", run_id)
    finally:
        with _inflight_lock:
            _inflight.discard(run_id)


def start_workflow(db: Session, workflow: Workflow, trigger_source: str = "manual",
                   context: Optional[dict[str, Any]] = None, user: Optional[User] = None,
                   background: Optional[bool] = None) -> WorkflowRun:
    run = create_run(db, workflow, trigger_source, context, user.id if user else None)
    db.commit()
    dispatch(run.id, background)
    db.refresh(run)
    return run


# --------------------------------------------------------------------------- execution
def _finish(db: Session, run: WorkflowRun, status: str, error: Optional[str] = None) -> None:
    now = utcnow()
    run.status = status
    run.error = error
    run.finished_at = now
    run.next_retry_at = None
    if run.started_at:
        run.duration_ms = (now - run.started_at).total_seconds() * 1000


def _fail(db: Session, run: WorkflowRun, error: str) -> None:
    _finish(db, run, "failed", error)
    log_event(db, action="workflow.run_failed", message=f"Run #{run.id} of '{run.workflow.name}' failed: {error}",
              actor_type="workflow", actor_name=run.workflow.name, workflow_run_id=run.id, status="failed",
              level="error", entity_type="workflow", entity_id=run.workflow_id)
    notify_leadership(db, f"Workflow failed: {run.workflow.name}", f"Run #{run.id}: {error}", type="error",
                      category="workflow", link=f"#/workflows?run={run.id}", dedupe_key=f"wf-failed:{run.id}")
    db.commit()


def _append_result(run: WorkflowRun, entry: dict[str, Any]) -> None:
    results = [r for r in (run.step_results or []) if r.get("index") != entry["index"]]
    results.append(entry)
    run.step_results = sorted(results, key=lambda r: r["index"])


def _compact(value: Any, depth: int = 0) -> Any:
    if depth > 3:
        return "…"
    if isinstance(value, dict):
        return {k: _compact(v, depth + 1) for k, v in list(value.items())[:30]}
    if isinstance(value, list):
        return [_compact(v, depth + 1) for v in value[:50]]
    if isinstance(value, str):
        return value[:2000]
    return value


def execute_run(db: Session, run_id: int, agent_ctx: Optional[AgentContext] = None) -> dict[str, Any]:
    run = db.get(WorkflowRun, run_id)
    if run is None:
        raise WorkflowError(f"Workflow run {run_id} not found")
    if run.status not in ("pending", "retrying", "running"):
        return {"summary": f"Run #{run.id} is {run.status}; nothing to execute", "status": run.status}
    workflow = run.workflow
    steps = list(workflow.steps or [])
    run.status = "running"
    run.started_at = run.started_at or utcnow()
    run.next_retry_at = None
    run.error = None
    db.commit()

    while True:
        db.refresh(run)
        if run.status in ("paused", "cancelled"):
            return {"summary": f"Run #{run.id} {run.status} at step {run.current_step + 1}", "status": run.status}
        if run.current_step >= len(steps):
            _finish(db, run, "completed")
            log_event(db, action="workflow.run_completed",
                      message=f"Run #{run.id} of '{workflow.name}' completed {len(steps)} step(s)",
                      actor_type="workflow", actor_name=workflow.name, workflow_run_id=run.id,
                      duration_ms=run.duration_ms, entity_type="workflow", entity_id=workflow.id)
            db.commit()
            return {"summary": f"Run #{run.id} of '{workflow.name}' completed", "status": "completed"}

        index = run.current_step
        step = steps[index]
        step_type = STEP_TYPES.get(step.get("type", ""))
        name = step.get("name") or (step_type.label if step_type else step.get("type"))
        entry: dict[str, Any] = {"index": index, "id": step.get("id") or f"step{index + 1}", "name": name,
                                 "type": step.get("type"), "started_at": iso(utcnow())}
        context = dict(run.context or {})

        if step_type is None:
            _append_result(run, {**entry, "status": "failed", "error": f"Unknown step type '{step.get('type')}'"})
            _fail(db, run, f"Unknown step type '{step.get('type')}'")
            return {"summary": f"Run #{run.id} failed: unknown step type", "status": "failed"}

        skip_reason = None
        if step.get("enabled", True) is False:
            skip_reason = "Step disabled"
        elif step.get("condition") and not conditions_match(step["condition"], context, step.get("condition_match", "all")):
            skip_reason = "Condition not met"
        if skip_reason:
            _append_result(run, {**entry, "status": "skipped", "reason": skip_reason})
            run.current_step = index + 1
            db.commit()
            continue

        params = dict(step.get("params") or {})
        agent_ctx = agent_ctx or AgentContext(triggered_by="workflow")
        agent_ctx.workflow_run_id = run.id
        sc = StepContext(db=db, run=run, step=step, params=params, context=context, agent_ctx=agent_ctx)

        approval: Optional[Approval] = None
        if step_type.sensitive or step.get("requires_approval"):
            approval = approval_service.find_for_step(db, run.id, index)
            if approval is None:
                try:
                    spec = step_type.approval_builder(sc) if step_type.approval_builder else build_default_gate(sc, name)
                except Exception as exc:
                    _append_result(run, {**entry, "status": "failed", "error": str(exc)})
                    _fail(db, run, f"Could not prepare approval for '{name}': {exc}")
                    return {"summary": f"Run #{run.id} failed preparing approval", "status": "failed"}
                approval = approval_service.create_approval(
                    db, title=spec["title"], description=spec.get("description", ""),
                    action_type=spec.get("action_type", "workflow_gate"), payload=spec.get("payload", {}),
                    risk_level=spec.get("risk_level", "medium"), provider=spec.get("provider"),
                    requested_by=f"{workflow.name} (Workflow Agent)", requested_by_user_id=run.triggered_by_id,
                    workflow_run_id=run.id, step_index=index, entity_type="workflow_run", entity_id=run.id)
            if approval.status == "pending":
                _append_result(run, {**entry, "status": "waiting_approval", "approval_id": approval.id})
                run.status = "waiting_approval"
                db.commit()
                return {"summary": f"Run #{run.id} waiting for approval #{approval.id} ({name})",
                        "status": "waiting_approval", "approval_id": approval.id}
            if approval.status in ("rejected", "cancelled"):
                _append_result(run, {**entry, "status": "rejected", "approval_id": approval.id,
                                     "reason": approval.decision_note or f"Approval {approval.status}"})
                if step.get("on_reject", "skip") == "cancel":
                    _finish(db, run, "cancelled", f"Step '{name}' was rejected")
                    db.commit()
                    return {"summary": f"Run #{run.id} cancelled after rejection", "status": "cancelled"}
                run.current_step = index + 1
                db.commit()
                continue
            sc.approval = approval

        started = time.perf_counter()
        try:
            output = step_type.handler(sc) or {}
        except Exception as exc:
            db.rollback()
            run = db.get_one(WorkflowRun, run_id)
            db.refresh(run)
            run.attempts = (run.attempts or 0) + 1
            error = f"Step '{name}' failed (attempt {run.attempts}): {exc}"
            if approval is not None:
                approval = db.get_one(Approval, approval.id)
                approval.execution_status = "failed"
                approval.execution_result = {"error": str(exc)}
            if run.attempts <= workflow.max_retries:
                delay = workflow.retry_delay_seconds * (2 ** (run.attempts - 1))
                run.status = "retrying"
                run.total_retries = (run.total_retries or 0) + 1
                run.next_retry_at = utcnow() + timedelta(seconds=delay)
                retry_message = f"{error}. Retrying in {delay}s."
                run.error = retry_message
                _append_result(run, {**entry, "status": "retry_scheduled", "error": str(exc), "attempts": run.attempts})
                log_event(db, action="workflow.step_retry", message=retry_message, actor_type="workflow",
                          actor_name=workflow.name, workflow_run_id=run.id, status="failed", level="warning",
                          entity_type="workflow", entity_id=workflow.id)
                db.commit()
                return {"summary": retry_message, "status": "retrying"}
            _append_result(run, {**entry, "status": "failed", "error": str(exc), "attempts": run.attempts,
                                 "duration_ms": round((time.perf_counter() - started) * 1000, 1)})
            _fail(db, run, error)
            return {"summary": error, "status": "failed"}

        duration = round((time.perf_counter() - started) * 1000, 1)
        db.refresh(run)
        output = _compact(output)
        new_context = dict(run.context or {})
        new_context.update({k: v for k, v in output.items() if not isinstance(v, dict) or k == "external_result"})
        step_outputs = dict(new_context.get("steps") or {})
        step_outputs[entry["id"]] = output
        new_context["steps"] = step_outputs
        run.context = new_context
        _append_result(run, {**entry, "status": "completed", "output": output, "duration_ms": duration,
                             "attempts": (run.attempts or 0) + 1,
                             **({"approval_id": approval.id} if approval else {})})
        run.current_step = index + 1
        run.attempts = 0
        log_event(db, action="workflow.step_completed", message=f"'{workflow.name}' run #{run.id}: {name} completed",
                  actor_type="workflow", actor_name=workflow.name, workflow_run_id=run.id, duration_ms=duration,
                  entity_type="workflow", entity_id=workflow.id, details={"output": output})
        db.commit()


def build_default_gate(sc: StepContext, name: str) -> dict[str, Any]:
    return {"title": f"Approve '{name}' in {sc.run.workflow.name}", "action_type": "workflow_gate",
            "description": "This step is configured to require human approval before it runs.",
            "risk_level": sc.params.get("risk_level", "medium"), "payload": {"step": name}}


# --------------------------------------------------------------------------- run control
def pause_run(db: Session, run: WorkflowRun, user: User) -> WorkflowRun:
    if run.status not in ("pending", "running", "retrying", "waiting_approval"):
        raise WorkflowError(f"Cannot pause a run that is {run.status}")
    run.paused_from_status = run.status
    run.status = "paused"
    log_user_action(db, user, "workflow.run_paused", f"Paused run #{run.id} of '{run.workflow.name}'",
                    entity_type="workflow_run", entity_id=run.id)
    db.commit()
    return run


def resume_run(db: Session, run: WorkflowRun, user: User) -> WorkflowRun:
    if run.status != "paused":
        raise WorkflowError(f"Cannot resume a run that is {run.status}")
    previous = run.paused_from_status
    run.paused_from_status = None
    log_user_action(db, user, "workflow.run_resumed", f"Resumed run #{run.id} of '{run.workflow.name}'",
                    entity_type="workflow_run", entity_id=run.id)
    if previous == "waiting_approval":
        approval = approval_service.find_for_step(db, run.id, run.current_step)
        if approval is not None and approval.status == "pending":
            run.status = "waiting_approval"
            db.commit()
            return run
    if previous == "retrying" and run.next_retry_at and run.next_retry_at > utcnow():
        run.status = "retrying"
        db.commit()
        return run
    run.status = "pending"
    db.commit()
    dispatch(run.id)
    db.refresh(run)
    return run


def cancel_run(db: Session, run: WorkflowRun, user: User) -> WorkflowRun:
    if run.status in TERMINAL_RUN_STATUSES:
        raise WorkflowError(f"Cannot cancel a run that is {run.status}")
    _finish(db, run, "cancelled", f"Cancelled by {user.full_name}")
    approval_service.cancel_for_run(db, run.id, f"Workflow run cancelled by {user.full_name}")
    log_user_action(db, user, "workflow.run_cancelled", f"Cancelled run #{run.id} of '{run.workflow.name}'",
                    entity_type="workflow_run", entity_id=run.id)
    db.commit()
    return run


def retry_run(db: Session, run: WorkflowRun, user: User) -> WorkflowRun:
    if run.status not in ("failed", "retrying"):
        raise WorkflowError(f"Only failed or retrying runs can be retried (run is {run.status})")
    run.status = "pending"
    run.attempts = 0
    run.next_retry_at = None
    run.error = None
    run.finished_at = None
    log_user_action(db, user, "workflow.run_retried", f"Retried run #{run.id} of '{run.workflow.name}' from step "
                    f"{run.current_step + 1}", entity_type="workflow_run", entity_id=run.id)
    db.commit()
    dispatch(run.id)
    db.refresh(run)
    return run


def resume_after_approval(db: Session, approval: Approval) -> None:
    run = db.get(WorkflowRun, approval.workflow_run_id)
    if run is None:
        return
    if run.status == "waiting_approval":
        run.status = "pending"
        db.commit()
        dispatch(run.id)
    elif run.status == "paused" and run.paused_from_status == "waiting_approval":
        run.paused_from_status = "pending"
        db.commit()


# --------------------------------------------------------------------------- scheduling
def run_due_schedules(db: Session) -> list[int]:
    now = utcnow()
    run_ids = []
    due = db.scalars(select(Workflow).where(Workflow.is_active.is_(True), Workflow.trigger_type == "schedule",
                                            Workflow.next_run_at.is_not(None), Workflow.next_run_at <= now))
    for workflow in due:
        if not workflow.schedule_interval_minutes:
            continue
        active = db.scalar(select(WorkflowRun.id).where(WorkflowRun.workflow_id == workflow.id,
                                                       WorkflowRun.status.in_(("pending", "running")))
                           .limit(1))
        workflow.next_run_at = now + timedelta(minutes=workflow.schedule_interval_minutes)
        if active:
            continue
        run = create_run(db, workflow, "schedule", {"scheduled_at": iso(now)})
        run_ids.append(run.id)
    db.commit()
    for run_id in run_ids:
        dispatch(run_id)
    return run_ids


def process_due_retries(db: Session) -> list[int]:
    now = utcnow()
    run_ids = []
    for run in db.scalars(select(WorkflowRun).where(WorkflowRun.status == "retrying",
                                                    WorkflowRun.next_retry_at <= now)):
        run.status = "pending"
        run_ids.append(run.id)
    db.commit()
    for run_id in run_ids:
        dispatch(run_id)
    return run_ids


def process_queued(db: Session, older_than_seconds: int = 20) -> list[int]:
    """Dispatch pending runs that were never picked up (e.g. queued while the Workflow Agent was paused)."""
    cutoff = utcnow() - timedelta(seconds=older_than_seconds)
    run_ids = [r.id for r in db.scalars(select(WorkflowRun).where(WorkflowRun.status == "pending",
                                                                  WorkflowRun.created_at <= cutoff))]
    with _inflight_lock:
        run_ids = [r for r in run_ids if r not in _inflight]
    for run_id in run_ids:
        dispatch(run_id)
    return run_ids


def due_work_count(db: Session) -> int:
    now = utcnow()
    scheduled = db.scalars(select(Workflow.id).where(Workflow.is_active.is_(True), Workflow.trigger_type == "schedule",
                                                     Workflow.next_run_at <= now)).all()
    retries = db.scalars(select(WorkflowRun.id).where(WorkflowRun.status == "retrying",
                                                      WorkflowRun.next_retry_at <= now)).all()
    queued = db.scalars(select(WorkflowRun.id).where(WorkflowRun.status == "pending")).all()
    return len(scheduled) + len(retries) + len(queued)


def active_run_count(db: Session) -> int:
    return len(db.scalars(select(WorkflowRun.id).where(WorkflowRun.status.in_(ACTIVE_RUN_STATUSES))).all())
