"""Workflow Agent: executes workflow runs, scheduled workflows, retries and approved resumptions."""
from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents.base import AgentContext, BaseAgent
from app.database.models import WorkflowRun


class WorkflowAgent(BaseAgent):
    key = "workflow"
    name = "Workflow Agent"
    description = "Executes approved workflows step by step, evaluates conditions, handles retries, pauses for " \
                  "human approval and resumes runs once a decision is made."
    capabilities = ("workflow_execution", "conditions", "retries", "approval_resumption", "scheduling")

    def assigned_work(self, db: Session) -> dict[str, Any]:
        rows = dict(db.execute(select(WorkflowRun.status, func.count(WorkflowRun.id))
                               .where(WorkflowRun.status.in_(("pending", "running", "waiting_approval", "retrying",
                                                              "paused")))
                               .group_by(WorkflowRun.status)).all())
        active = sum(rows.values())
        waiting = rows.get("waiting_approval", 0)
        return {"queue": active, "label": f"{active} active run(s), {waiting} waiting for approval"}

    def execute(self, db: Session, payload: dict[str, Any], ctx: AgentContext) -> dict[str, Any]:
        from app.workflows import engine

        action = payload.get("action", "process_due")
        if action == "execute_run":
            return engine.execute_run(db, int(payload["run_id"]), AgentContext(
                triggered_by="workflow", user_id=ctx.user_id, ai=ctx.ai))
        if action == "process_due":
            scheduled = engine.run_due_schedules(db)
            retries = engine.process_due_retries(db)
            queued = engine.process_queued(db, older_than_seconds=0 if payload.get("include_fresh") else 20)
            total = len(scheduled) + len(retries) + len(queued)
            summary = (f"Dispatched {total} run(s): {len(scheduled)} scheduled, {len(retries)} retries, "
                       f"{len(queued)} queued") if total else "No scheduled, retrying or queued workflow work was due"
            return {"summary": summary, "scheduled_run_ids": scheduled, "retried_run_ids": retries,
                    "queued_run_ids": queued, "dispatched": total}
        raise ValueError(f"Unknown workflow agent action '{action}'")
