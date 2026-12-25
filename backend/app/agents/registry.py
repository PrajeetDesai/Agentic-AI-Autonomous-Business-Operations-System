"""Registry of the eight AI Business Ops agents."""
from __future__ import annotations

from app.agents.base import BaseAgent
from app.agents.document_agent import DocumentAgent
from app.agents.email_agent import EmailAgent
from app.agents.manager_agent import ManagerAgent
from app.agents.monitoring_agent import MonitoringAgent
from app.agents.priority_agent import PriorityAgent
from app.agents.reporting_agent import ReportingAgent
from app.agents.task_agent import TaskAgent
from app.agents.workflow_agent import WorkflowAgent

_AGENTS: dict[str, BaseAgent] = {agent.key: agent for agent in (
    ManagerAgent(), EmailAgent(), DocumentAgent(), TaskAgent(), PriorityAgent(),
    WorkflowAgent(), ReportingAgent(), MonitoringAgent(),
)}


def get_agent(key: str) -> BaseAgent:
    try:
        return _AGENTS[key]
    except KeyError as exc:
        raise KeyError(f"Unknown agent '{key}'") from exc


def all_agents() -> list[BaseAgent]:
    return list(_AGENTS.values())
