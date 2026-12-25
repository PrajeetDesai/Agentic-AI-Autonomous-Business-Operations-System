"""Base class for all AI Business Ops agents: run tracking, statistics, error handling and logging."""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.llm import AIService
from app.core.constants import DEFAULT_DEPARTMENTS
from app.database.models import Agent, Department
from app.database.session import utcnow
from app.services.log_service import log_event

logger = logging.getLogger("bizops.agents")


class AgentError(Exception):
    pass


class AgentDisabledError(AgentError):
    pass


@dataclass
class AgentContext:
    triggered_by: str = "system"          # user | workflow | scheduler | manager | system
    user_id: Optional[int] = None
    workflow_run_id: Optional[int] = None
    ai: Optional[AIService] = None
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def llm(self) -> AIService:
        """The AI service. BaseAgent.run() sets it before execute() is called."""
        if self.ai is None:
            raise AgentError("AI service is not initialised for this agent run")
        return self.ai


class BaseAgent:
    key: str = "base"
    name: str = "Base Agent"
    description: str = ""
    capabilities: tuple[str, ...] = ()

    # ------------------------------------------------------------------ helpers
    def record(self, db: Session) -> Agent:
        agent = db.scalar(select(Agent).where(Agent.key == self.key))
        if agent is None:
            agent = Agent(key=self.key, name=self.name, description=self.description)
            db.add(agent)
            db.flush()
        return agent

    @staticmethod
    def department_names(db: Session) -> str:
        names = list(db.scalars(select(Department.name).order_by(Department.name)))
        return ", ".join(names or [n for n, _ in DEFAULT_DEPARTMENTS])

    def assigned_work(self, db: Session) -> dict[str, Any]:  # pragma: no cover - overridden
        return {"queue": 0, "label": "No queued work"}

    # ------------------------------------------------------------------ execution
    def execute(self, db: Session, payload: dict[str, Any], ctx: AgentContext) -> dict[str, Any]:
        raise NotImplementedError

    def run(self, db: Session, payload: Optional[dict[str, Any]] = None, ctx: Optional[AgentContext] = None) -> dict[str, Any]:
        ctx = ctx or AgentContext()
        ctx.ai = ctx.ai or AIService(db)
        payload = payload or {}
        agent = self.record(db)
        if not agent.enabled:
            log_event(db, action=f"agent.{self.key}.skipped", message=f"{self.name} is paused; run skipped",
                      actor_type="agent", actor_name=self.name, agent_key=self.key, status="skipped",
                      level="warning", user_id=ctx.user_id, workflow_run_id=ctx.workflow_run_id, commit=True)
            raise AgentDisabledError(f"{self.name} is paused. Enable it in the AI Agent Control Center.")

        agent.status = "running"
        db.commit()
        started = time.perf_counter()
        calls_before = len(ctx.llm.calls)
        try:
            result = self.execute(db, payload, ctx) or {}
        except Exception as exc:
            db.rollback()
            duration = (time.perf_counter() - started) * 1000
            agent = self.record(db)
            self._update_stats(agent, duration, success=False)
            agent.status = "error"
            agent.last_error = str(exc)[:2000]
            agent.last_error_at = utcnow()
            log_event(db, action=f"agent.{self.key}.failed", message=f"{self.name} failed: {exc}",
                      actor_type="agent", actor_name=self.name, agent_key=self.key, status="failed", level="error",
                      user_id=ctx.user_id, workflow_run_id=ctx.workflow_run_id, duration_ms=duration,
                      details={"payload": _safe(payload), "error": str(exc)})
            db.commit()
            logger.exception("%s failed", self.name)
            raise AgentError(f"{self.name} failed: {exc}") from exc

        duration = (time.perf_counter() - started) * 1000
        agent = self.record(db)
        self._update_stats(agent, duration, success=True)
        agent.status = "idle"
        summary = str(result.get("summary") or f"{self.name} completed")
        agent.last_result_summary = summary[:1000]
        ai_calls = [c.as_dict() for c in ctx.llm.calls[calls_before:]]
        fallbacks = [c for c in ai_calls if c["used_fallback"]]
        log_event(db, action=f"agent.{self.key}.completed", message=summary, actor_type="agent",
                  actor_name=self.name, agent_key=self.key, status="success",
                  level="warning" if fallbacks else "info", user_id=ctx.user_id,
                  workflow_run_id=ctx.workflow_run_id, duration_ms=duration,
                  details={"triggered_by": ctx.triggered_by, "payload": _safe(payload),
                           "result": _safe({k: v for k, v in result.items() if k != "summary"}),
                           "ai_calls": ai_calls[:20]})
        db.commit()
        result["duration_ms"] = round(duration, 2)
        result["agent"] = self.key
        return result

    @staticmethod
    def _update_stats(agent: Agent, duration_ms: float, success: bool) -> None:
        agent.total_runs = (agent.total_runs or 0) + 1
        if success:
            agent.successful_runs = (agent.successful_runs or 0) + 1
        else:
            agent.failed_runs = (agent.failed_runs or 0) + 1
        agent.total_processing_ms = (agent.total_processing_ms or 0) + duration_ms
        agent.avg_processing_ms = agent.total_processing_ms / agent.total_runs
        agent.last_duration_ms = duration_ms
        agent.last_run_at = utcnow()


def _safe(value: Any, depth: int = 0) -> Any:
    """Make a value JSON-friendly and bounded for log storage."""
    if depth > 4:
        return "…"
    if isinstance(value, dict):
        return {str(k): _safe(v, depth + 1) for k, v in list(value.items())[:40]}
    if isinstance(value, (list, tuple)):
        return [_safe(v, depth + 1) for v in list(value)[:40]]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value[:1000] if isinstance(value, str) else value
    return str(value)[:500]
