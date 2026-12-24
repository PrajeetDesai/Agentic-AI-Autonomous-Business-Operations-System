"""Business event bus: starts event-triggered workflows whose conditions match."""
from __future__ import annotations

from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.constants import ACTIVE_RUN_STATUSES
from app.database.models import Workflow, WorkflowRun
from app.services import settings_service
from app.services.log_service import log_event
from app.workflows import engine
from app.workflows.conditions import conditions_match

AUTOMATION_TOGGLES = {
    "email.received": "automation.auto_process_emails",
    "document.uploaded": "automation.auto_process_documents",
}


def emit(db: Session, event: str, payload: dict[str, Any], user_id: Optional[int] = None,
         parent_run_id: Optional[int] = None) -> list[int]:
    """Commit pending changes, then start matching workflows. Returns the new run ids."""
    db.commit()
    toggle = AUTOMATION_TOGGLES.get(event)
    if toggle and not settings_service.get_setting(db, toggle):
        return []
    workflows = list(db.scalars(select(Workflow).where(Workflow.is_active.is_(True), Workflow.trigger_type == "event",
                                                       Workflow.trigger_event == event)))
    run_ids: list[int] = []
    for workflow in workflows:
        context = {"trigger": {"event": event, **payload}, **payload}
        if parent_run_id:
            context["parent_run_id"] = parent_run_id
        try:
            matched = conditions_match(workflow.conditions, context, workflow.condition_match)
        except ValueError as exc:
            log_event(db, action="workflow.condition_error", message=f"'{workflow.name}': {exc}",
                      actor_type="workflow", actor_name=workflow.name, status="failed", level="warning")
            continue
        if not matched:
            log_event(db, action="workflow.trigger_skipped",
                      message=f"'{workflow.name}' not started for {event}: conditions not met",
                      actor_type="workflow", actor_name=workflow.name, status="skipped",
                      entity_type="workflow", entity_id=workflow.id)
            continue
        duplicate = next((r for r in db.scalars(select(WorkflowRun).where(
            WorkflowRun.workflow_id == workflow.id, WorkflowRun.trigger_source == "event",
            WorkflowRun.status.in_(ACTIVE_RUN_STATUSES))) if (r.context or {}).get("trigger") == context["trigger"]), None)
        if duplicate is not None:
            log_event(db, action="workflow.trigger_deduplicated",
                      message=f"'{workflow.name}' not started for {event}: run #{duplicate.id} is already handling it",
                      actor_type="workflow", actor_name=workflow.name, status="skipped",
                      entity_type="workflow", entity_id=workflow.id)
            continue
        run = engine.create_run(db, workflow, "event", context, user_id)
        run_ids.append(run.id)
    db.commit()
    for run_id in run_ids:
        engine.dispatch(run_id)
    return run_ids
