"""Workflow engine: event triggers, conditions, approvals, retries, pause/resume/cancel and scheduling."""
from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.database.models import Approval, Task, User, Workflow, WorkflowRun
from app.database.session import utcnow
from app.services import approval_service, email_service
from app.workflows import engine, events
from app.workflows.conditions import conditions_match, evaluate_condition, render
from app.workflows.steps import STEP_TYPES, StepType


def _admin(db) -> User:
    return db.scalar(select(User).where(User.email == "admin@opspilot.local"))


def _manager(db) -> User:
    return db.scalar(select(User).where(User.email == "manager@opspilot.local"))


def _workflow(db, key: str) -> Workflow:
    return db.scalar(select(Workflow).where(Workflow.key == key))


def _custom_workflow(db, steps, max_retries=0) -> Workflow:
    wf = Workflow(name=f"Test {uuid.uuid4().hex[:6]}", trigger_type="manual", steps=steps, max_retries=max_retries,
                  retry_delay_seconds=1)
    db.add(wf)
    db.commit()
    return wf


def test_condition_operators():
    ctx = {"email": {"category": "finance", "count": 3}, "tags": ["urgent", "vip"], "flag": True}
    assert evaluate_condition({"field": "email.category", "op": "eq", "value": "Finance"}, ctx)
    assert evaluate_condition({"field": "email.count", "op": "gte", "value": 3}, ctx)
    assert evaluate_condition({"field": "tags", "op": "contains", "value": "urgent"}, ctx)
    assert evaluate_condition({"field": "email.category", "op": "in", "value": "hr, finance"}, ctx)
    assert evaluate_condition({"field": "missing", "op": "not_exists"}, ctx)
    assert evaluate_condition({"field": "flag", "op": "is_true"}, ctx)
    assert not conditions_match([{"field": "email.count", "op": "gt", "value": 5},
                                 {"field": "flag", "op": "is_true"}], ctx, "all")
    assert conditions_match([{"field": "email.count", "op": "gt", "value": 5},
                             {"field": "flag", "op": "is_true"}], ctx, "any")
    assert render("{email.count} new, {unknown}", ctx) == "3 new, {unknown}"


def test_email_event_triggers_email_to_task_and_assignment(client, db):
    email = email_service.ingest_email(db, provider="manual", external_id=f"wf-{uuid.uuid4().hex}",
                                       sender_email="ops@vendor.com", sender_name="Vendor Ops",
                                       subject="Please update the shipping manifest",
                                       body="Hello,\nPlease update the shipping manifest for order 7781 by Friday.\n")
    assert email is not None
    run_ids = events.emit(db, "email.received", {"email_ids": [email.id], "email_count": 1, "provider": "manual"})
    assert len(run_ids) == 1
    run = db.get(WorkflowRun, run_ids[0])
    db.refresh(run)
    assert run.status == "completed", run.error
    statuses = {r["id"]: r["status"] for r in run.step_results}
    assert statuses["analyze"] == "completed" and statuses["create_tasks"] == "completed"
    task_ids = run.context["task_ids"]
    assert task_ids
    # task.created event started the Automatic Task Assignment workflow
    assign_run = db.scalar(select(WorkflowRun).where(WorkflowRun.workflow_id == _workflow(db, "auto_assignment").id)
                           .order_by(WorkflowRun.id.desc()))
    assert assign_run is not None and assign_run.status == "completed"
    db.expire_all()
    assert db.get(Task, task_ids[0]).assignee_id is not None


def test_sensitive_step_requires_approval_then_resumes(client, db):
    wf = _workflow(db, "daily_summary")
    run = engine.start_workflow(db, wf, "manual", user=_manager(db), background=False)
    db.refresh(run)
    assert run.status == "waiting_approval"
    approval = db.scalar(select(Approval).where(Approval.workflow_run_id == run.id))
    assert approval.action_type == "send_email" and approval.payload["to"]
    # requester cannot approve their own request
    with pytest.raises(approval_service.ApprovalError):
        approval_service.decide(db, approval, _manager(db), "approved")
    approval_service.decide(db, approval, _admin(db), "approved", "Looks good")
    db.expire_all()
    run = db.get(WorkflowRun, run.id)
    approval = db.get(Approval, approval.id)
    assert run.status == "completed", run.error
    assert approval.executed and approval.execution_status == "succeeded"
    assert approval.execution_result["simulated"] is True
    assert approval_service.verify(approval)
    approval.decision_note = "tampered"
    assert not approval_service.verify(approval)
    db.rollback()


def test_rejected_step_is_skipped(client, db):
    run = engine.start_workflow(db, _workflow(db, "daily_summary"), "manual", user=_manager(db), background=False)
    approval = db.scalar(select(Approval).where(Approval.workflow_run_id == run.id))
    approval_service.decide(db, approval, _admin(db), "rejected", "Not today")
    db.expire_all()
    run = db.get(WorkflowRun, run.id)
    assert run.status == "completed"
    assert run.step_results[-1]["status"] == "rejected"
    assert not db.get(Approval, approval.id).executed


def test_retries_then_failure(client, db, monkeypatch):
    calls = {"n": 0}

    def boom(sc):
        calls["n"] += 1
        raise RuntimeError("downstream unavailable")

    monkeypatch.setitem(STEP_TYPES, "test_fail", StepType("test_fail", "Failing step", "", "control", boom))
    wf = _custom_workflow(db, [{"id": "fail", "type": "test_fail"}], max_retries=1)
    run = engine.start_workflow(db, wf, "manual", background=False)
    db.refresh(run)
    assert run.status == "retrying" and run.next_retry_at is not None
    run.next_retry_at = utcnow() - timedelta(seconds=1)
    db.commit()
    engine.process_due_retries(db)
    db.expire_all()
    run = db.get(WorkflowRun, run.id)
    assert run.status == "failed" and calls["n"] == 2 and run.total_retries == 1
    # manual retry restarts from the failed step
    monkeypatch.setitem(STEP_TYPES, "test_fail", StepType("test_fail", "Now passing", "", "control", lambda sc: {"ok": 1}))
    engine.retry_run(db, run, _admin(db))
    db.expire_all()
    assert db.get(WorkflowRun, run.id).status == "completed"


def test_pause_resume_cancel(client, db):
    wf = _custom_workflow(db, [{"id": "gate", "type": "approval_gate", "params": {"title": "Gate"}},
                               {"id": "after", "type": "score_priorities"}])
    run = engine.start_workflow(db, wf, "manual", background=False)
    db.refresh(run)
    assert run.status == "waiting_approval"
    admin = _admin(db)
    engine.pause_run(db, run, admin)
    assert run.status == "paused"
    with pytest.raises(engine.WorkflowError):
        engine.pause_run(db, run, admin)
    engine.resume_run(db, run, admin)
    assert run.status == "waiting_approval"
    engine.cancel_run(db, run, admin)
    assert run.status == "cancelled"
    assert db.scalar(select(Approval).where(Approval.workflow_run_id == run.id)).status == "cancelled"


def test_condition_skips_step(client, db):
    wf = _custom_workflow(db, [{"id": "maybe", "type": "score_priorities",
                                "condition": {"field": "flag", "op": "is_true"}}])
    run = engine.start_workflow(db, wf, "manual", context={"flag": False}, background=False)
    db.refresh(run)
    assert run.status == "completed" and run.step_results[0]["status"] == "skipped"


def test_scheduled_workflow_runs_when_due(client, db):
    wf = _workflow(db, "department_performance")
    wf.next_run_at = utcnow() - timedelta(minutes=1)
    db.commit()
    run_ids = engine.run_due_schedules(db)
    assert run_ids
    db.expire_all()
    assert db.get(WorkflowRun, run_ids[0]).status == "completed"
    assert db.get(Workflow, wf.id).next_run_at > utcnow()


def test_scheduler_tick(client):
    from app.services.scheduler import scheduler

    scheduler.last_monitoring_at = None  # other tests may already have run a pass in this interval
    summary = scheduler.tick()
    assert "scheduled" in summary and "monitoring" in summary
    assert scheduler.status()["tick_count"] >= 1
