"""Shared domain constants."""

ROLES = ("admin", "manager", "employee")

TASK_STATUSES = ("todo", "in_progress", "review", "done", "cancelled")
OPEN_TASK_STATUSES = ("todo", "in_progress", "review")
PRIORITY_LEVELS = ("low", "medium", "high", "critical")
PRIORITY_WEIGHTS = {"low": 0.5, "medium": 1.0, "high": 2.0, "critical": 3.0}
TASK_SOURCES = ("manual", "email", "document", "workflow", "agent")

EMAIL_CATEGORIES = (
    "request", "support", "finance", "meeting", "sales", "hr",
    "legal", "information", "marketing", "spam", "other",
)
EMAIL_STATUSES = ("new", "processing", "processed", "archived", "replied", "failed")
NON_ACTIONABLE_CATEGORIES = ("marketing", "spam", "information")

DOCUMENT_TYPES = (
    "invoice", "contract", "report", "proposal", "policy",
    "request", "meeting_notes", "spreadsheet", "other",
)
DOCUMENT_STATUSES = ("uploaded", "processing", "processed", "failed")
ALLOWED_DOCUMENT_EXTENSIONS = {".pdf": "pdf", ".docx": "docx", ".xlsx": "xlsx", ".csv": "csv", ".txt": "txt"}

AGENT_KEYS = ("manager", "email", "document", "task", "priority", "workflow", "reporting", "monitoring")
AGENT_STATUSES = ("idle", "running", "paused", "error")

RUN_STATUSES = ("pending", "running", "waiting_approval", "paused", "retrying", "completed", "failed", "cancelled")
ACTIVE_RUN_STATUSES = ("pending", "running", "waiting_approval", "paused", "retrying")
TERMINAL_RUN_STATUSES = ("completed", "failed", "cancelled")

APPROVAL_STATUSES = ("pending", "approved", "rejected", "cancelled")
RISK_LEVELS = ("low", "medium", "high")

DEFAULT_DEPARTMENTS = (
    ("Operations", "Core business operations and coordination"),
    ("Finance", "Accounting, invoicing, budgets and payments"),
    ("Sales", "Revenue, proposals, leads and client accounts"),
    ("Customer Support", "Customer issues, tickets and service quality"),
    ("Human Resources", "People operations, hiring and payroll"),
    ("Legal", "Contracts, compliance and regulatory matters"),
    ("IT", "Infrastructure, systems access and technical support"),
)

CATEGORY_DEPARTMENT = {
    "finance": "Finance",
    "hr": "Human Resources",
    "support": "Customer Support",
    "legal": "Legal",
    "sales": "Sales",
    "meeting": "Operations",
    "request": "Operations",
    "information": "Operations",
    "other": "Operations",
}

DEPARTMENT_KEYWORDS = {
    "Finance": ["invoice", "payment", "budget", "expense", "refund", "billing", "purchase order", "reimburse", "tax", "payroll run", "accounts"],
    "Sales": ["proposal", "client", "deal", "lead", "quote", "quotation", "rfp", "renewal", "demo", "prospect", "pricing"],
    "Customer Support": ["customer", "ticket", "complaint", "issue", "support", "refund request", "escalation", "service"],
    "Human Resources": ["hire", "hiring", "candidate", "interview", "onboarding", "leave", "vacation", "benefits", "training", "employee", "payroll"],
    "Legal": ["contract", "agreement", "nda", "compliance", "legal", "gdpr", "regulation", "audit", "policy review", "terms"],
    "IT": ["server", "laptop", "password", "vpn", "access", "software", "outage", "network", "database", "security patch", "it support", "deploy"],
    "Operations": ["vendor", "logistics", "inventory", "schedule", "meeting", "process", "operations", "facility", "shipment"],
}


def priority_level_from_score(score: int) -> str:
    if score >= 80:
        return "critical"
    if score >= 60:
        return "high"
    if score >= 35:
        return "medium"
    return "low"
