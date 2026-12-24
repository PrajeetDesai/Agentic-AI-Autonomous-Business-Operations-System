"""Role-based access control matrix."""
from __future__ import annotations

PERMISSIONS: dict[str, str] = {
    "users:read": "View users",
    "users:manage": "Create, edit and deactivate users",
    "departments:manage": "Create, edit and delete departments",
    "tasks:read_all": "View all tasks",
    "tasks:create": "Create tasks",
    "tasks:update_all": "Edit any task",
    "tasks:update_own": "Edit tasks assigned to or created by the user",
    "tasks:delete": "Delete tasks",
    "tasks:assign": "Assign tasks to employees and departments",
    "emails:read": "View emails",
    "emails:process": "Run AI processing on emails and sync inboxes",
    "emails:reply": "Draft replies and request sending (approval required)",
    "documents:read": "View documents",
    "documents:upload": "Upload documents",
    "documents:process": "Run AI processing on documents",
    "documents:delete": "Delete documents",
    "workflows:read": "View workflows and runs",
    "workflows:manage": "Create, edit and delete workflows",
    "workflows:execute": "Run, pause, resume, retry and cancel workflows",
    "approvals:read": "View approval requests",
    "approvals:decide": "Approve or reject requests",
    "agents:read": "View AI agents",
    "agents:control": "Run, enable and pause AI agents",
    "reports:read": "View reports",
    "reports:export": "Generate and export reports",
    "logs:read": "View activity logs",
    "settings:read": "View system settings",
    "settings:manage": "Change system settings",
    "integrations:manage": "Connect and configure external integrations",
}

_MANAGER_EXCLUDED = {"users:manage", "departments:manage", "settings:manage", "integrations:manage"}

ROLE_PERMISSIONS: dict[str, set[str]] = {
    "admin": set(PERMISSIONS),
    "manager": set(PERMISSIONS) - _MANAGER_EXCLUDED,
    "employee": {
        "tasks:create",
        "tasks:update_own",
        "emails:read",
        "documents:read",
        "documents:upload",
        "documents:process",
        "workflows:read",
        "approvals:read",
        "agents:read",
        "reports:read",
    },
}


def permissions_for(role: str) -> list[str]:
    return sorted(ROLE_PERMISSIONS.get(role, set()))


def has_permission(role: str, permission: str) -> bool:
    return permission in ROLE_PERMISSIONS.get(role, set())
