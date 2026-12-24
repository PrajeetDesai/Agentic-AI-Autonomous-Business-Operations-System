"""The eight agents and LangGraph orchestration."""
from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.agents.base import AgentContext, AgentDisabledError
from app.agents.registry import all_agents, get_agent
from app.database.models import Agent, Email, ExecutionLog, Report, Task
from app.database.session import utcnow
from app.services import email_service, task_service


def _new_email(db, subject: str, body: str) -> Email:
    email = email_service.ingest_email(db, provider="manual", external_id=f"t-{uuid.uuid4().hex}",
                                       sender_email="client@example.com", sender_name="Casey Client",
                                       subject=subject, body=body)
    assert email is not None
    db.commit()
    return email


def test_eight_agents_registered(client, db):
    assert {a.key for a in all_agents()} == {"manager", "email", "document", "task", "priority", "workflow",
                                             "reporting", "monitoring"}
    assert db.scalar(select(Agent).where(Agent.key == "manager")) is not None


def test_email_then_task_agent(client, db):
    email = _new_email(db, "Need the Q4 audit pack", "Hello,\nPlease prepare the Q4 audit pack for the auditors "
                       "by Friday.\nThanks")
    result = get_agent("email").run(db, {"email_ids": [email.id]}, AgentContext(triggered_by="test"))
    assert result["processed"] == 1
    db.refresh(email)
    assert email.status == "processed" and email.requires_action and email.action_items
    created = get_agent("task").run(db, {"action": "create_from_emails", "email_ids": [email.id], "auto_assign": True})
    assert created["tasks_created"] >= 1
    task = db.get(Task, created["created_task_ids"][0])
    assert task.source == "email" and task.source_id == email.id
    assert 0 <= task.priority_score <= 100
    assert task.assignee_id is not None
    # running again detects the duplicate instead of creating a second task
    again = get_agent("task").run(db, {"action": "create_from_emails", "email_ids": [email.id]})
    assert again["tasks_created"] == 0 and again["duplicates_skipped"] >= 1


def test_priority_agent_flags_overdue(client, db):
    task, _ = task_service.create_task(db, title=f"Overdue check {uuid.uuid4().hex[:6]}", base_priority="medium",
                                       due_date=utcnow() - timedelta(days=2), check_duplicates=False)
    assert task is not None
    db.commit()
    result = get_agent("priority").run(db, {})
    db.refresh(task)
    assert task.is_overdue and task.priority_score >= 60
    assert task.id in result["overdue_task_ids"]
    assert any(f["label"] == "Deadline passed" for f in task.priority_factors)


def test_reporting_and_monitoring_agents(client, db):
    report = get_agent("reporting").run(db, {"report_type": "weekly", "notify": False})
    assert db.get(Report, report["report_id"]).narrative["headline"]
    health = get_agent("monitoring").run(db, {"send_reminders": False})
    assert 0 <= health["health_score"] <= 100
    assert isinstance(health["alerts"], list)


def test_paused_agent_refuses_to_run(client, db):
    record = db.scalar(select(Agent).where(Agent.key == "reporting"))
    record.enabled = False
    db.commit()
    try:
        with pytest.raises(AgentDisabledError):
            get_agent("reporting").run(db, {"report_type": "daily"})
        assert db.scalar(select(ExecutionLog).where(ExecutionLog.action == "agent.reporting.skipped"))
    finally:
        record.enabled = True
        db.commit()


def test_manager_langgraph_orchestration(client, db):
    _new_email(db, "Please renew the parking permits", "Hi,\nPlease renew the office parking permits before "
               "January 10.\nRegards")
    result = get_agent("manager").run(db, {"goal": "full_cycle", "include_report": True},
                                      AgentContext(triggered_by="test"))
    assert result["plan"][0] == "email"
    assert "reporting" in result["plan"]
    nodes = [t["node"] for t in result["trace"]]
    assert nodes[0] == "planner" and nodes[-1] == "finalize"
    assert all(t["status"] in ("success", "skipped") for t in result["trace"])
    assert db.scalar(select(Agent).where(Agent.key == "manager")).total_runs >= 1


def test_manager_skips_paused_agent(client, db):
    record = db.scalar(select(Agent).where(Agent.key == "monitoring"))
    record.enabled = False
    db.commit()
    try:
        result = get_agent("manager").run(db, {"goal": "health_check"})
        assert any(t.get("node") == "monitoring" and t["status"] == "skipped" for t in result["trace"])
    finally:
        record.enabled = True
        db.commit()


def test_unknown_goal_fails_cleanly(client, db):
    from app.agents.base import AgentError

    with pytest.raises(AgentError):
        get_agent("manager").run(db, {"goal": "launch_rockets"})
    assert db.scalar(select(Agent).where(Agent.key == "manager")).last_error
