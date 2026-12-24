"""Manager Agent: coordinates the specialist agents with a LangGraph state machine.

Graph:  START -> planner -> (route) -> <agent node> -> (route) -> ... -> finalize -> END

The planner builds an ordered plan (LLM structured output validated by ``OrchestrationPlan``,
or the heuristic planner in Mock AI mode). A conditional router walks the plan, invoking each
specialist agent node; paused or failing agents are recorded and skipped so the cycle completes.
"""
from __future__ import annotations

import json
import operator
import time
from collections.abc import Hashable
from typing import Annotated, Any, Required, TypedDict, cast

from langgraph.graph import END, START, StateGraph
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents import heuristics, prompts
from app.agents.base import AgentContext, AgentDisabledError, AgentError, BaseAgent
from app.core.constants import OPEN_TASK_STATUSES
from app.database.models import Approval, Document, Email, Task
from app.database.session import utcnow
from app.schemas.ai import OrchestrationPlan

AGENT_ORDER = ["email", "document", "task", "priority", "workflow", "reporting", "monitoring"]
GOALS = {
    "full_cycle": "Run a complete autonomous operations cycle",
    "process_inbox": "Triage the inbox and convert requests into tasks",
    "process_documents": "Analyse pending documents and convert requests into tasks",
    "prioritize": "Re-prioritise work and check operational health",
    "daily_report": "Refresh priorities and produce a business report",
    "health_check": "Run an operational health check",
}


def _merge(left: dict, right: dict) -> dict:
    return {**(left or {}), **(right or {})}


class OpsState(TypedDict, total=False):
    goal: Required[str]
    params: dict
    snapshot: dict
    plan: list[str]
    reasoning: str
    planner: str
    cursor: int
    results: Annotated[dict, _merge]
    trace: Annotated[list, operator.add]
    errors: Annotated[list, operator.add]
    summary: str


def _compact(result: dict[str, Any]) -> dict[str, Any]:
    keep = {}
    for key, value in result.items():
        if isinstance(value, (str, int, float, bool)) or value is None:
            keep[key] = value
        elif isinstance(value, list):
            keep[key] = value[:10]
    return keep


class ManagerAgent(BaseAgent):
    key = "manager"
    name = "Manager Agent"
    description = "Coordinates all specialist agents with a LangGraph workflow: plans which agents should run, " \
                  "routes work between them and compiles an operations summary."
    capabilities = ("planning", "orchestration", "routing", "summaries")

    def assigned_work(self, db: Session) -> dict[str, Any]:
        snapshot = self.snapshot(db)
        pending = snapshot["unprocessed_emails"] + snapshot["unprocessed_documents"] + snapshot["pending_task_sources"]
        return {"queue": pending, "label": f"{pending} item(s) across the inbox, documents and task sources"}

    @staticmethod
    def snapshot(db: Session) -> dict[str, int]:
        from app.workflows.engine import due_work_count

        def count(stmt) -> int:
            return db.scalar(stmt) or 0

        open_filter = Task.status.in_(OPEN_TASK_STATUSES)
        return {
            "unprocessed_emails": count(select(func.count(Email.id)).where(Email.status.in_(("new", "failed")))),
            "unprocessed_documents": count(select(func.count(Document.id)).where(Document.status.in_(("uploaded", "failed")))),
            "pending_task_sources": count(select(func.count(Email.id)).where(
                Email.status == "processed", Email.requires_action.is_(True), Email.tasks_generated.is_(False)))
            + count(select(func.count(Document.id)).where(Document.status == "processed",
                                                         Document.tasks_generated.is_(False))),
            "unassigned_tasks": count(select(func.count(Task.id)).where(open_filter, Task.assignee_id.is_(None))),
            "open_tasks": count(select(func.count(Task.id)).where(open_filter)),
            "overdue_tasks": count(select(func.count(Task.id)).where(open_filter, Task.due_date < utcnow())),
            "due_workflow_items": due_work_count(db),
            "pending_approvals": count(select(func.count(Approval.id)).where(Approval.status == "pending")),
        }

    # ------------------------------------------------------------------ graph construction
    def build_graph(self, db: Session, ctx: AgentContext):
        from app.agents.registry import get_agent

        def planner(state: OpsState) -> dict:
            goal = state["goal"]
            params = state.get("params") or {}
            snapshot = self.snapshot(db)
            include_report = bool(params.get("include_report")) or goal == "daily_report"
            plan, meta = ctx.llm.structured(
                "orchestration_plan", prompts.MANAGER_SYSTEM,
                prompts.manager_prompt(goal, json.dumps(snapshot), include_report), OrchestrationPlan,
                lambda: heuristics.plan_operations(goal, snapshot, include_report),
            )
            allowed = set(heuristics.GOAL_STEPS.get(goal, AGENT_ORDER)) | ({"reporting"} if include_report else set())
            steps = sorted({s for s in plan.steps if s in allowed}, key=AGENT_ORDER.index)
            if params.get("email_ids") and "email" in allowed and "email" not in steps:
                steps = sorted(set(steps) | {"email"}, key=AGENT_ORDER.index)
            if params.get("document_ids") and "document" in allowed and "document" not in steps:
                steps = sorted(set(steps) | {"document"}, key=AGENT_ORDER.index)
            planner_label = "heuristic" if ctx.llm.is_mock or meta.used_fallback else ctx.llm.provider_name
            return {"snapshot": snapshot, "plan": steps, "reasoning": plan.reasoning, "planner": planner_label,
                    "cursor": 0, "trace": [{"node": "planner", "status": "success", "planner": planner_label,
                                            "summary": f"Plan: {' → '.join(steps) or 'nothing to do'}",
                                            "duration_ms": meta.duration_ms}]}

        def route(state: OpsState) -> str:
            plan = state.get("plan") or []
            cursor = state.get("cursor", 0)
            return plan[cursor] if cursor < len(plan) else "finalize"

        def payload_for(key: str, params: dict) -> dict:
            if key == "email":
                return {"email_ids": params["email_ids"]} if params.get("email_ids") else {}
            if key == "document":
                return {"document_ids": params["document_ids"]} if params.get("document_ids") else {}
            if key == "task":
                payload: dict[str, Any] = {"action": "create_from_pending", "auto_assign": True}
                if params.get("email_ids"):
                    payload["email_ids"] = params["email_ids"]
                if params.get("document_ids"):
                    payload["document_ids"] = params["document_ids"]
                return payload
            if key == "workflow":
                return {"action": "process_due"}
            if key == "reporting":
                return {"report_type": params.get("report_type", "daily")}
            return {}

        def make_node(key: str):
            def node(state: OpsState) -> dict:
                agent: BaseAgent = get_agent(key)
                started = time.perf_counter()
                entry: dict[str, Any] = {"node": key, "agent": agent.name}
                update: dict[str, Any] = {"cursor": state.get("cursor", 0) + 1}
                try:
                    result = agent.run(db, payload_for(key, state.get("params") or {}), AgentContext(
                        triggered_by="manager", user_id=ctx.user_id, ai=ctx.ai))
                    entry.update(status="success", summary=result.get("summary"))
                    update["results"] = {key: _compact(result)}
                except AgentDisabledError as exc:
                    entry.update(status="skipped", summary=str(exc))
                except AgentError as exc:
                    entry.update(status="failed", summary=str(exc))
                    update["errors"] = [{"agent": key, "error": str(exc)}]
                entry["duration_ms"] = round((time.perf_counter() - started) * 1000, 1)
                update["trace"] = [entry]
                return update
            return node

        def finalize(state: OpsState) -> dict:
            trace = [t for t in state.get("trace", []) if t.get("node") != "planner"]
            ok = sum(1 for t in trace if t["status"] == "success")
            parts = [f"{t['agent']}: {t['summary']}" for t in trace if t["status"] == "success" and t.get("summary")]
            summary = f"{GOALS.get(state['goal'], state['goal'])} – {ok}/{len(trace)} agent(s) succeeded"
            if not trace:
                summary = f"{GOALS.get(state['goal'], state['goal'])} – nothing required attention"
            return {"summary": summary, "trace": [{"node": "finalize", "status": "success",
                                                   "summary": " | ".join(parts)[:1500] or summary}]}

        graph = StateGraph(OpsState)
        graph.add_node("planner", planner)
        for key in AGENT_ORDER:
            graph.add_node(key, make_node(key))
        graph.add_node("finalize", finalize)
        graph.add_edge(START, "planner")
        destinations: dict[Hashable, str] = {key: key for key in [*AGENT_ORDER, "finalize"]}
        graph.add_conditional_edges("planner", route, destinations)
        for key in AGENT_ORDER:
            graph.add_conditional_edges(key, route, destinations)
        graph.add_edge("finalize", END)
        return graph.compile()

    # ------------------------------------------------------------------ entry point
    def execute(self, db: Session, payload: dict[str, Any], ctx: AgentContext) -> dict[str, Any]:
        goal = payload.get("goal", "full_cycle")
        if goal not in GOALS:
            raise ValueError(f"Unknown goal '{goal}'. Choose one of: {', '.join(GOALS)}")
        params = {k: v for k, v in payload.items() if k != "goal"}
        graph = self.build_graph(db, ctx)
        final = cast(OpsState, graph.invoke({"goal": goal, "params": params, "results": {}, "trace": [], "errors": []},
                                            {"recursion_limit": 40}))
        return {"summary": final.get("summary", "Cycle complete"), "goal": goal, "plan": final.get("plan", []),
                "reasoning": final.get("reasoning", ""), "planner": final.get("planner"),
                "snapshot": final.get("snapshot", {}), "trace": final.get("trace", []),
                "results": final.get("results", {}), "errors": final.get("errors", [])}
