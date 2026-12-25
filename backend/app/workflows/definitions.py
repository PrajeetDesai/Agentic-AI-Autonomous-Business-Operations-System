"""Built-in, configurable workflow templates seeded on first start."""
from __future__ import annotations

from typing import Any

BUILTIN_WORKFLOWS: list[dict[str, Any]] = [
    {
        "key": "email_to_task",
        "name": "Email to Task Creation",
        "description": "When new emails arrive, the Email Agent triages them, the Task Agent converts action items "
                       "into tasks and the Priority Agent scores them. Leadership is notified about urgent mail.",
        "trigger_type": "event", "trigger_event": "email.received",
        "conditions": [{"field": "email_count", "op": "gt", "value": 0}],
        "steps": [
            {"id": "analyze", "type": "analyze_emails", "name": "Analyze incoming emails"},
            {"id": "create_tasks", "type": "create_tasks_from_emails", "name": "Create tasks from action items",
             "condition": {"field": "actionable_count", "op": "gt", "value": 0}},
            {"id": "prioritize", "type": "score_priorities", "name": "Score task priorities",
             "condition": {"field": "tasks_created", "op": "gt", "value": 0}},
            {"id": "notify_urgent", "type": "notify", "name": "Alert leadership about urgent email",
             "condition": {"field": "urgent_count", "op": "gt", "value": 0},
             "params": {"recipients": "leadership", "type": "warning", "title": "Urgent email triaged",
                        "message": "{urgent_count} urgent email(s) were processed and {tasks_created} task(s) "
                                   "created automatically."}},
        ],
    },
    {
        "key": "document_to_task",
        "name": "Document to Task Creation",
        "description": "When documents are uploaded or imported, the Document Agent extracts information and the "
                       "Task Agent converts requests and deadlines into tasks.",
        "trigger_type": "event", "trigger_event": "document.uploaded",
        "conditions": [{"field": "document_count", "op": "gt", "value": 0}],
        "steps": [
            {"id": "analyze", "type": "analyze_documents", "name": "Analyze uploaded documents"},
            {"id": "create_tasks", "type": "create_tasks_from_documents", "name": "Convert requests into tasks",
             "condition": {"field": "actionable_count", "op": "gt", "value": 0}},
            {"id": "prioritize", "type": "score_priorities", "name": "Score task priorities",
             "condition": {"field": "tasks_created", "op": "gt", "value": 0}},
            {"id": "notify", "type": "notify", "name": "Notify leadership",
             "condition": {"field": "tasks_created", "op": "gt", "value": 0},
             "params": {"recipients": "leadership", "type": "info", "title": "Document requests converted to tasks",
                        "message": "{documents_analyzed} document(s) analysed, {tasks_created} task(s) created."}},
        ],
    },
    {
        "key": "auto_assignment",
        "name": "Automatic Task Assignment",
        "description": "When unassigned tasks are created, the Task Agent assigns each one to the least-loaded "
                       "employee in the matching department and notifies the assignees.",
        "trigger_type": "event", "trigger_event": "task.created",
        "conditions": [{"field": "unassigned_count", "op": "gt", "value": 0}],
        "steps": [
            {"id": "assign", "type": "auto_assign_tasks", "name": "Assign tasks by workload",
             "params": {"scope": "trigger"}},
            {"id": "notify", "type": "notify", "name": "Notify assignees",
             "condition": {"field": "assigned_count", "op": "gt", "value": 0},
             "params": {"recipients": "assignees", "type": "info", "title": "New work assigned",
                        "message": "{assigned_count} task(s) were assigned automatically by the Task Agent."}},
        ],
    },
    {
        "key": "overdue_escalation",
        "name": "Overdue Task Escalation",
        "description": "Every hour, the Priority Agent detects overdue work. Newly overdue tasks are escalated to "
                       "managers, and an escalation email is sent after human approval.",
        "trigger_type": "schedule", "schedule_interval_minutes": 60,
        "steps": [
            {"id": "prioritize", "type": "score_priorities", "name": "Detect overdue tasks"},
            {"id": "escalate", "type": "escalate_overdue", "name": "Escalate overdue tasks",
             "condition": {"field": "overdue_count", "op": "gt", "value": 0}},
            {"id": "email", "type": "send_email", "name": "Email escalation summary (approval required)",
             "condition": {"field": "newly_escalated", "op": "gt", "value": 0},
             "params": {"to": "managers", "subject": "Escalation: {newly_escalated} overdue task(s)",
                        "body": "Hello,\n\n{escalation_summary}\n\nPlease review these tasks in AI Business Ops.\n\n"
                                "AI Business Ops Workflow Agent"}},
        ],
    },
    {
        "key": "daily_summary",
        "name": "Daily Business Summary",
        "description": "Every day the Reporting Agent generates a business summary, notifies leadership in-app and "
                       "emails the summary after approval.",
        "trigger_type": "schedule", "schedule_interval_minutes": 1440,
        "steps": [
            {"id": "report", "type": "generate_report", "name": "Generate daily summary",
             "params": {"report_type": "daily"}},
            {"id": "notify", "type": "notify", "name": "Notify leadership",
             "params": {"recipients": "leadership", "type": "success", "title": "Daily business summary ready",
                        "message": "{report_headline}", "link": "#/reports"}},
            {"id": "email", "type": "send_email", "name": "Email summary to leadership (approval required)",
             "params": {"to": "leadership", "subject": "{report_title}",
                        "body": "{report_headline}\n\n{report_summary}\n\nOpen AI Business Ops for the full report."}},
        ],
    },
    {
        "key": "department_performance",
        "name": "Department Performance Reporting",
        "description": "Every week the Reporting Agent analyses department and employee performance and shares the "
                       "report with leadership.",
        "trigger_type": "schedule", "schedule_interval_minutes": 10080,
        "steps": [
            {"id": "report", "type": "generate_report", "name": "Generate department performance report",
             "params": {"report_type": "department"}},
            {"id": "notify", "type": "notify", "name": "Share with leadership",
             "params": {"recipients": "leadership", "type": "success", "title": "Department performance report ready",
                        "message": "{report_headline}", "link": "#/reports"}},
        ],
    },
]
