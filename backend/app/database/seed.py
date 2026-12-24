"""Idempotent seeding of reference data (departments, agents, workflows, integrations) and demo data."""
from __future__ import annotations

import logging
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.constants import DEFAULT_DEPARTMENTS
from app.core.security import hash_password
from app.database.models import Agent, Department, Email, IntegrationConnection, Task, User, Workflow
from app.database.session import utcnow

logger = logging.getLogger("opspilot.seed")

DEMO_USERS = [
    # email, name, role, department, job title
    ("admin@opspilot.local", "Alex Morgan", "admin", "Operations", "Head of Operations"),
    ("manager@opspilot.local", "Priya Sharma", "manager", "Operations", "Operations Manager"),
    ("david.chen@opspilot.local", "David Chen", "manager", "Finance", "Finance Manager"),
    ("rachel.adams@opspilot.local", "Rachel Adams", "manager", "Customer Support", "Support Manager"),
    ("employee@opspilot.local", "Emma Wilson", "employee", "Operations", "Operations Analyst"),
    ("ethan.clark@opspilot.local", "Ethan Clark", "employee", "Operations", "Logistics Coordinator"),
    ("liam.johnson@opspilot.local", "Liam Johnson", "employee", "Finance", "Accountant"),
    ("sofia.garcia@opspilot.local", "Sofia Garcia", "employee", "Customer Support", "Support Specialist"),
    ("mia.thompson@opspilot.local", "Mia Thompson", "employee", "Customer Support", "Support Specialist"),
    ("noah.brown@opspilot.local", "Noah Brown", "employee", "IT", "Systems Engineer"),
    ("olivia.davis@opspilot.local", "Olivia Davis", "employee", "Sales", "Account Executive"),
    ("james.miller@opspilot.local", "James Miller", "employee", "Human Resources", "HR Generalist"),
    ("ava.martinez@opspilot.local", "Ava Martinez", "employee", "Legal", "Legal Counsel"),
]

# title, department, assignee email, base priority, status, created days ago, due offset days, completed days ago
HISTORICAL_TASKS = [
    ("Reconcile November vendor statements", "Finance", "liam.johnson", "high", "done", 12, -6, 7),
    ("Update customer support macros for the holiday season", "Customer Support", "sofia.garcia", "medium", "done", 10, -3, 4),
    ("Patch VPN gateway firmware", "IT", "noah.brown", "critical", "done", 9, -5, 6),
    ("Prepare Q4 sales pipeline review", "Sales", "olivia.davis", "high", "done", 8, -1, 2),
    ("Publish updated remote work policy", "Human Resources", "james.miller", "medium", "done", 13, -4, 5),
    ("Review supplier NDA for Initech", "Legal", "ava.martinez", "medium", "done", 7, -2, 3),
    ("Consolidate warehouse inventory report", "Operations", "ethan.clark", "medium", "done", 6, -1, 1),
    ("Close out October expense claims", "Finance", "liam.johnson", "low", "done", 14, -9, 10),
    ("Resolve billing discrepancy for Greenleaf", "Customer Support", "mia.thompson", "high", "done", 5, -2, 2),
    ("Migrate shared drive permissions", "IT", "noah.brown", "high", "in_progress", 5, 2, None),
    ("Draft onboarding guide for new analysts", "Human Resources", "james.miller", "medium", "in_progress", 4, 5, None),
    ("Audit open customer escalations", "Customer Support", "mia.thompson", "high", "review", 6, 1, None),
    ("Negotiate logistics carrier rates for Q1", "Operations", "employee", "high", "todo", 6, -2, None),
    ("Renew software license for design tools", "IT", "noah.brown", "medium", "todo", 8, -1, None),
    ("Collect signed contractor agreements", "Legal", "ava.martinez", "high", "todo", 5, -3, None),
    ("Prepare board meeting financial pack", "Finance", "david.chen", "critical", "in_progress", 2, 3, None),
    ("Plan customer satisfaction survey", "Customer Support", None, "low", "todo", 1, 10, None),
    ("Schedule annual fire safety drill", "Operations", None, "medium", "todo", 1, 6, None),
    ("Update the 2027 price list", "Sales", "olivia.davis", "medium", "todo", 2, 8, None),
]


def seed_departments(db: Session) -> dict[str, Department]:
    existing = {d.name: d for d in db.scalars(select(Department))}
    for name, description in DEFAULT_DEPARTMENTS:
        if name not in existing:
            dept = Department(name=name, description=description)
            db.add(dept)
            existing[name] = dept
    db.flush()
    return existing


def seed_demo_users(db: Session, departments: dict[str, Department]) -> None:
    if (db.scalar(select(func.count(User.id))) or 0) > 0:
        return
    password_hash = hash_password(settings.DEMO_PASSWORD)
    for email, name, role, dept, title in DEMO_USERS:
        db.add(User(email=email, full_name=name, role=role, hashed_password=password_hash,
                    department_id=departments[dept].id if dept in departments else None, job_title=title))
    db.flush()
    logger.info("Seeded %d demo users", len(DEMO_USERS))


def seed_agents(db: Session) -> None:
    from app.agents.registry import all_agents

    existing = {a.key: a for a in db.scalars(select(Agent))}
    for agent in all_agents():
        record = existing.get(agent.key)
        if record is None:
            db.add(Agent(key=agent.key, name=agent.name, description=agent.description,
                         config={"capabilities": list(agent.capabilities)}))
        else:
            record.name, record.description = agent.name, agent.description
            record.config = {**(record.config or {}), "capabilities": list(agent.capabilities)}
            if record.status == "running":  # recover from an interrupted shutdown
                record.status = "idle"
    db.flush()


def seed_workflows(db: Session) -> None:
    from app.workflows.definitions import BUILTIN_WORKFLOWS

    now = utcnow()
    existing = set(db.scalars(select(Workflow.key).where(Workflow.key.is_not(None))))
    for definition in BUILTIN_WORKFLOWS:
        if definition["key"] in existing:
            continue
        interval = definition.get("schedule_interval_minutes")
        db.add(Workflow(
            key=definition["key"], name=definition["name"], description=definition["description"],
            is_builtin=True, is_active=True, trigger_type=definition["trigger_type"],
            trigger_event=definition.get("trigger_event"), schedule_interval_minutes=interval,
            conditions=definition.get("conditions", []), steps=definition["steps"], max_retries=2,
            retry_delay_seconds=30, next_run_at=now + timedelta(minutes=interval) if interval else None,
        ))
    db.flush()


def seed_integrations(db: Session) -> None:
    from app.integrations.registry import PROVIDERS

    existing = set(db.scalars(select(IntegrationConnection.provider)))
    for provider, meta in PROVIDERS.items():
        if provider in existing:
            continue
        connected = settings.SEED_DEMO_DATA and provider != "outlook"
        db.add(IntegrationConnection(
            provider=provider, status="connected" if connected else "disconnected", mode="mock",
            access_mode="read_only", scopes=list(meta["read_scopes"]) if connected else [],
            account_email=f"demo-{provider}@opspilot.local" if connected else None,
        ))
    db.flush()


def seed_demo_operations(db: Session) -> None:
    """Populate a realistic operating history by running the real agent pipeline in Mock AI mode."""
    if db.scalar(select(func.count(Email.id))) or db.scalar(select(func.count(Task.id))):
        return
    from app.agents.base import AgentContext
    from app.agents.llm import AIService
    from app.agents.registry import get_agent
    from app.integrations.sample_data import SAMPLE_EMAILS, sample_drive_content
    from app.services import document_service, email_service, task_service

    now = utcnow()
    ctx = AgentContext(triggered_by="system", ai=AIService(db, force_mock=True))
    users = {u.email.split("@")[0]: u for u in db.scalars(select(User))}
    departments = {d.name: d for d in db.scalars(select(Department))}

    # 1. Inbox: 12 emails over the last 3 days; the newest 3 stay unprocessed for live demos.
    emails = []
    for i, sample in enumerate(SAMPLE_EMAILS[:12]):
        emails.append(email_service.ingest_email(
            db, provider="gmail", external_id=f"seed-{i}", sender_email=sample["sender_email"],
            sender_name=sample["sender_name"], subject=sample["subject"], body=sample["body"],
            received_at=now - timedelta(hours=70 - i * 6), recipients="operations@opspilot.local"))
    db.commit()
    get_agent("email").run(db, {"email_ids": [e.id for e in emails[:9]]}, ctx)
    get_agent("task").run(db, {"action": "create_from_emails", "auto_assign": True}, ctx)

    # 2. Historical tasks with completions, in-flight work and overdue items.
    for title, dept, assignee, base, status, created_ago, due_offset, completed_ago in HISTORICAL_TASKS:
        task, _ = task_service.create_task(
            db, title=title, description=f"{title}. Tracked by the {dept} team.", base_priority=base,
            department_id=departments[dept].id, assignee_id=users[assignee].id if assignee else None,
            due_date=(now + timedelta(days=due_offset)).replace(hour=17, minute=0, second=0, microsecond=0),
            created_by=users["manager"], check_duplicates=False)
        assert task is not None  # duplicate checks are off, so a task is always created
        task.created_at = now - timedelta(days=created_ago, hours=3)
        if status != "todo":
            task.started_at = task.created_at + timedelta(hours=6)
        if status == "done":
            task.completed_at = now - timedelta(days=completed_ago, hours=2)
            task_service.record_history(db, task, users[assignee].full_name if assignee else "System",
                                        "status_changed", "status", "in_progress", "done")
        task.status = status
    db.commit()

    # 3. Documents analysed by the Document Agent and converted into tasks.
    admin = users["admin"]
    for external_id, name in (("mock-drive-003", "Security-audit-findings.txt"),
                              ("mock-drive-004", "Project-rollout-plan.xlsx")):
        document_service.store_document(db, name, sample_drive_content(external_id, now), uploaded_by=admin)
    db.commit()
    get_agent("document").run(db, {}, ctx)
    get_agent("task").run(db, {"action": "create_from_documents", "auto_assign": True}, ctx)

    # 4. Priorities, a report, a health check and a pending approval.
    get_agent("priority").run(db, {}, ctx)
    get_agent("reporting").run(db, {"report_type": "daily", "notify": False}, ctx)
    get_agent("monitoring").run(db, {"send_reminders": False}, ctx)
    rfp = next((e for e in emails if "proposal" in e.subject.lower()), None)
    if rfp is not None and rfp.reply_draft:
        email_service.request_reply(db, rfp, users["manager"], rfp.reply_draft)
    db.commit()
    logger.info("Seeded demo operations data")


def seed_all(db: Session) -> None:
    departments = seed_departments(db)
    if settings.SEED_DEMO_DATA:
        seed_demo_users(db, departments)
    seed_agents(db)
    seed_workflows(db)
    seed_integrations(db)
    db.commit()
    if settings.SEED_DEMO_DATA:
        try:
            seed_demo_operations(db)
        except Exception:
            db.rollback()
            logger.exception("Demo data seeding failed")
            if settings.ENV == "test":
                raise
