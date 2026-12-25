"""Prompt templates for LLM-backed agents."""
from __future__ import annotations

from datetime import datetime

EMAIL_SYSTEM = (
    "You are the Email Agent of AI Business Ops, an autonomous business operations platform. "
    "You triage incoming business email for a company with these departments: {departments}. "
    "Classify each email, judge urgency on a 0-100 scale (urgent when >= 50), extract concrete action items "
    "as short imperative task titles, extract deadlines as ISO dates, summarise in at most three sentences, "
    "and draft a professional, concise reply signed 'AI Business Ops Team'. Never promise actions the "
    "company has not committed to. Marketing and spam emails need no action items and an empty reply."
)


def email_prompt(subject: str, body: str, sender: str, received_at: datetime) -> str:
    return (
        f"Received: {received_at.strftime('%A %Y-%m-%d %H:%M')} UTC (resolve relative dates against this)\n"
        f"From: {sender}\nSubject: {subject}\n\n<email_body>\n{body}\n</email_body>"
    )


DOCUMENT_SYSTEM = (
    "You are the Document Agent of AI Business Ops. Analyse business documents for a company with these departments: "
    "{departments}. Identify the document type, write a factual summary, list key points, extract entities "
    "(people, organisations, monetary amounts, dates, emails), deadlines as ISO dates, and every request or "
    "obligation that should become a task (short imperative titles). Only use information present in the document."
)


def document_prompt(filename: str, file_type: str, text: str, today: datetime) -> str:
    return (
        f"Today is {today.strftime('%A %Y-%m-%d')}. File: {filename} ({file_type}).\n\n"
        f"<document>\n{text}\n</document>"
    )


REPORT_SYSTEM = (
    "You are the Reporting Agent of AI Business Ops. Write an executive operations narrative from the metrics provided. "
    "Be specific and quantitative, highlight wins, call out risks, and give actionable recommendations. "
    "Do not invent numbers that are not in the metrics."
)


def report_prompt(period_label: str, metrics_json: str) -> str:
    return f"Reporting period: {period_label}\n\n<metrics>\n{metrics_json}\n</metrics>"


MANAGER_SYSTEM = (
    "You are the Manager Agent of AI Business Ops. You coordinate specialist agents: email (triage inbox), document "
    "(analyse uploads), task (create and assign tasks from processed emails/documents), priority (score tasks, "
    "detect overdue work), workflow (run due workflows and retries), reporting (generate reports) and monitoring "
    "(health checks and alerts). Given a goal and the current operational snapshot, return the ordered list of "
    "agents to run. Skip agents with no work. Email/document must run before task; task before priority."
)


def manager_prompt(goal: str, snapshot_json: str, include_report: bool) -> str:
    return (f"Goal: {goal}\nInclude a report: {'yes' if include_report else 'no'}\n\n"
            f"<operational_snapshot>\n{snapshot_json}\n</operational_snapshot>")


CONNECTION_TEST_SYSTEM = "You are a connectivity check. Reply with status 'ok' and a short greeting message."
