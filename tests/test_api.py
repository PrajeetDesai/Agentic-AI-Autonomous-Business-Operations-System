"""REST API tests: every module through HTTP, including RBAC, validation, uploads, approvals and exports."""
from __future__ import annotations

import io
import uuid
from datetime import datetime, timedelta, timezone

import pytest


def _future(days: int = 3) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


# --------------------------------------------------------------------------- dashboard & search
def test_dashboard_org_and_personal(client, admin_headers, employee_headers):
    org = client.get("/api/dashboard/summary", headers=admin_headers)
    assert org.status_code == 200
    data = org.json()
    assert data["scope"] == "organization"
    for key in ("open_tasks", "overdue_tasks", "pending_approvals", "agents_total", "emails_new"):
        assert key in data["kpis"]
    charts = data["charts"]
    assert len(charts["trend"]["labels"]) == 14
    assert sum(charts["tasks_by_status"]["values"]) > 0
    assert charts["department_workload"]["labels"]
    assert len(charts["agent_runs"]["labels"]) == 8

    personal = client.get("/api/dashboard/summary", headers=employee_headers).json()
    assert personal["scope"] == "personal"
    assert "my_pending_requests" in personal["kpis"]


def test_dashboard_requires_auth(client):
    assert client.get("/api/dashboard/summary").status_code == 401


def test_global_search(client, admin_headers, employee_headers):
    res = client.get("/api/search", params={"q": "invoice"}, headers=admin_headers)
    assert res.status_code == 200
    assert res.json()["total"] >= 1
    emp = client.get("/api/search", params={"q": "invoice"}, headers=employee_headers).json()
    assert "users" not in emp["results"]
    assert client.get("/api/search", params={"q": "a"}, headers=admin_headers).status_code == 422


# --------------------------------------------------------------------------- tasks
def test_task_crud_duplicates_and_history(client, manager_headers):
    title = f"Prepare vendor compliance checklist {uuid.uuid4().hex[:5]}"
    res = client.post("/api/tasks", json={"title": title, "description": "Collect certificates", "due_date": _future(),
                                          "base_priority": "high", "tags": ["Compliance", "compliance"]},
                      headers=manager_headers)
    assert res.status_code == 201, res.text
    task = res.json()
    assert task["tags"] == ["compliance"]
    assert 0 <= task["priority_score"] <= 100

    dup = client.post("/api/tasks", json={"title": title}, headers=manager_headers)
    assert dup.status_code == 409
    assert dup.json()["detail"]["duplicates"][0]["id"] == task["id"]
    forced = client.post("/api/tasks", json={"title": title, "force": True}, headers=manager_headers)
    assert forced.status_code == 201

    check = client.post("/api/tasks/check-duplicates", json={"title": title}, headers=manager_headers).json()
    assert len(check["duplicates"]) >= 2

    upd = client.patch(f"/api/tasks/{task['id']}", json={"status": "in_progress"}, headers=manager_headers)
    assert upd.status_code == 200 and upd.json()["status"] == "in_progress"
    comment = client.post(f"/api/tasks/{task['id']}/comments", json={"text": "Started collecting"},
                          headers=manager_headers)
    assert comment.status_code == 201
    history = client.get(f"/api/tasks/{task['id']}/history", headers=manager_headers).json()
    actions = [h["action"] for h in history]
    assert {"created", "status_changed", "commented"} <= set(actions)

    detail = client.get(f"/api/tasks/{task['id']}", headers=manager_headers).json()
    assert detail["history"]
    deleted = client.delete(f"/api/tasks/{forced.json()['id']}", headers=manager_headers)
    assert deleted.status_code == 200


def test_task_validation_errors(client, manager_headers):
    res = client.post("/api/tasks", json={"title": "x", "base_priority": "extreme"}, headers=manager_headers)
    assert res.status_code == 422
    fields = {e["field"] for e in res.json()["errors"]}
    assert {"title", "base_priority"} <= fields
    assert client.patch("/api/tasks/999999", json={"status": "done"}, headers=manager_headers).status_code == 404


def test_task_list_board_stats_and_assignment(client, manager_headers):
    listing = client.get("/api/tasks", params={"sort": "due_date", "order": "asc", "page_size": 5},
                         headers=manager_headers).json()
    assert listing["total"] > 5 and len(listing["items"]) == 5
    board = client.get("/api/tasks/board", headers=manager_headers).json()
    assert set(board["columns"]) == {"todo", "in_progress", "review", "done"}
    stats = client.get("/api/tasks/stats", headers=manager_headers).json()
    assert stats["total"] >= stats["open"]

    created = client.post("/api/tasks", json={"title": f"Reconcile ledger accounts {uuid.uuid4().hex[:5]}",
                                              "description": "finance invoice reconciliation", "force": True},
                          headers=manager_headers).json()
    assigned = client.post(f"/api/tasks/{created['id']}/assign", json={"auto": True}, headers=manager_headers)
    assert assigned.status_code == 200, assigned.text
    assert assigned.json()["assignee"] is not None
    assert client.post(f"/api/tasks/{created['id']}/assign", json={}, headers=manager_headers).status_code == 422
    recalc = client.post("/api/tasks/recalculate-priorities", headers=manager_headers)
    assert recalc.status_code == 200 and recalc.json()["scored"] > 0
    assert client.get("/api/tasks/duplicates", headers=manager_headers).status_code == 200


def test_employee_task_visibility_and_permissions(client, employee_headers, manager_headers):
    mine = client.post("/api/tasks", json={"title": f"Update my onboarding notes {uuid.uuid4().hex[:5]}"},
                       headers=employee_headers)
    assert mine.status_code == 201
    listing = client.get("/api/tasks", params={"page_size": 200}, headers=employee_headers).json()
    me = client.get("/api/auth/me", headers=employee_headers).json()
    for task in listing["items"]:
        assert me["id"] in (task["assignee_id"], task["created_by_id"])

    other = client.post("/api/tasks", json={"title": f"Confidential budget review {uuid.uuid4().hex[:5]}",
                                            "force": True}, headers=manager_headers).json()
    assert client.get(f"/api/tasks/{other['id']}", headers=employee_headers).status_code == 403
    assert client.delete(f"/api/tasks/{mine.json()['id']}", headers=employee_headers).status_code == 403
    assert client.post("/api/tasks", json={"title": "Assign to someone else", "assignee_id": other["created_by_id"]},
                       headers=employee_headers).status_code == 403


# --------------------------------------------------------------------------- emails
def test_email_import_process_and_tasks(client, manager_headers):
    res = client.post("/api/emails", json={
        "sender_email": "ops@northwind.example", "sender_name": "Northwind Ops",
        "subject": "URGENT: Server outage affecting checkout",
        "body": "Hi team,\nCheckout is down for EU customers. Please restart the payment gateway service by today "
                "and send a status update to the customer success team by tomorrow.\nThanks",
    }, headers=manager_headers)
    assert res.status_code == 201, res.text
    email = res.json()["email"]
    assert res.json()["workflow_run_ids"], "email.received should start the Email to Task workflow"
    assert email["status"] == "processed"
    assert email["is_urgent"] is True
    assert email["action_items"]

    detail = client.get(f"/api/emails/{email['id']}", headers=manager_headers).json()
    assert detail["tasks"], "workflow should have created tasks from the action items"
    assert detail["mail_connected"] is True

    again = client.post(f"/api/emails/{email['id']}/create-tasks", headers=manager_headers).json()
    assert again["tasks_created"] == 0 and again["duplicates_skipped"] >= 1

    analyzed = client.post(f"/api/emails/{email['id']}/analyze", headers=manager_headers)
    assert analyzed.status_code == 200

    listing = client.get("/api/emails", params={"urgent": True, "search": "outage"}, headers=manager_headers).json()
    assert any(e["id"] == email["id"] for e in listing["items"])
    stats = client.get("/api/emails/stats", headers=manager_headers).json()
    assert stats["total"] > 0 and "by_category" in stats


def test_email_sync_process_archive_delete(client, manager_headers):
    synced = client.post("/api/emails/sync", headers=manager_headers)
    assert synced.status_code == 200, synced.text
    assert synced.json()["imported"] >= 1
    processed = client.post("/api/emails/process", json={"create_tasks": True}, headers=manager_headers)
    assert processed.status_code == 200

    new = client.post("/api/emails", json={"sender_email": "a@b.example", "subject": "Newsletter",
                                           "body": "Monthly newsletter content.", "process_now": False},
                      headers=manager_headers).json()["email"]
    assert new["status"] == "new"
    archived = client.post(f"/api/emails/{new['id']}/archive", headers=manager_headers).json()
    assert archived["status"] == "archived"
    restored = client.post(f"/api/emails/{new['id']}/archive", headers=manager_headers).json()
    assert restored["status"] == "new"
    assert client.delete(f"/api/emails/{new['id']}", headers=manager_headers).status_code == 200
    assert client.get(f"/api/emails/{new['id']}", headers=manager_headers).status_code == 404


def test_email_reply_requires_approval_and_executes(client, manager_headers, admin_headers):
    email = client.post("/api/emails", json={"sender_email": "client@contoso.example", "sender_name": "Contoso",
                                             "subject": "Question about invoice INV-2201",
                                             "body": "Could you confirm the due date of invoice INV-2201?"},
                        headers=manager_headers).json()["email"]
    assert email["reply_draft"]
    draft = client.put(f"/api/emails/{email['id']}/reply-draft", json={"body": "Edited draft"}, headers=manager_headers)
    assert draft.json()["reply_draft"] == "Edited draft"

    sent = client.post(f"/api/emails/{email['id']}/send-reply", json={"body": "The invoice is due on the 30th."},
                       headers=manager_headers)
    assert sent.status_code == 202, sent.text
    approval = sent.json()["approval"]
    assert approval["status"] == "pending" and approval["action_type"] == "send_email_reply"
    assert client.post(f"/api/emails/{email['id']}/send-reply", json={"body": "Second attempt body"},
                       headers=manager_headers).status_code == 400
    assert client.get(f"/api/emails/{email['id']}", headers=manager_headers).json()["status"] != "replied"

    # the requester (a manager) cannot approve their own request
    own = client.post(f"/api/approvals/{approval['id']}/approve", json={}, headers=manager_headers)
    assert own.status_code == 409
    decided = client.post(f"/api/approvals/{approval['id']}/approve", json={"note": "OK to send"},
                          headers=admin_headers)
    assert decided.status_code == 200, decided.text
    body = decided.json()
    assert body["status"] == "approved" and body["executed"] is True and body["signature_valid"] is True
    assert client.get(f"/api/emails/{email['id']}", headers=manager_headers).json()["status"] == "replied"
    verify = client.get(f"/api/approvals/{approval['id']}/verify", headers=admin_headers).json()
    assert verify["valid"] is True
    assert client.post(f"/api/approvals/{approval['id']}/reject", json={}, headers=admin_headers).status_code == 409


def test_meeting_request_and_rejection(client, manager_headers, admin_headers):
    email = client.post("/api/emails", json={"sender_email": "partner@fabrikam.example", "subject": "Kickoff meeting",
                                             "body": "Can we schedule a kickoff call next week?",
                                             "process_now": False}, headers=manager_headers).json()["email"]
    bad = client.post(f"/api/emails/{email['id']}/schedule-meeting",
                      json={"title": "Kickoff", "start": _future(), "attendees": ["not-an-email"]},
                      headers=manager_headers)
    assert bad.status_code == 422
    res = client.post(f"/api/emails/{email['id']}/schedule-meeting",
                      json={"title": "Kickoff call", "start": _future(5), "duration_minutes": 45},
                      headers=manager_headers)
    assert res.status_code == 202, res.text
    approval = res.json()["approval"]
    assert approval["payload"]["attendees"] == ["partner@fabrikam.example"]
    rejected = client.post(f"/api/approvals/{approval['id']}/reject", json={"note": "Not now"}, headers=admin_headers)
    assert rejected.status_code == 200 and rejected.json()["status"] == "rejected"
    assert rejected.json()["executed"] is False


def test_employee_cannot_process_or_reply(client, employee_headers):
    assert client.get("/api/emails", headers=employee_headers).status_code == 200
    assert client.post("/api/emails/sync", headers=employee_headers).status_code == 403
    assert client.post("/api/emails/process", json={}, headers=employee_headers).status_code == 403
    assert client.post("/api/emails/1/send-reply", json={"body": "hello there"}, headers=employee_headers).status_code == 403


# --------------------------------------------------------------------------- documents
def _pdf_bytes() -> bytes:
    from fpdf import FPDF

    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=12)
    for line in ("Service Agreement - Contoso Ltd", "Payment of $12,500 is due by 2027-01-15.",
                 "Please submit the signed contract to the legal team by 2027-01-10."):
        pdf.cell(0, 10, line, new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())


def _docx_bytes() -> bytes:
    import docx

    document = docx.Document()
    document.add_heading("Project Kickoff Notes", 1)
    document.add_paragraph("Attendees: Priya Sharma, Ethan Clark")
    document.add_paragraph("Action items:")
    document.add_paragraph("Prepare the migration runbook by Friday", style="List Bullet")
    document.add_paragraph("Schedule a security review with IT", style="List Bullet")
    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


def _xlsx_bytes() -> bytes:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.append(["Task", "Owner", "Due date", "Priority"])
    ws.append(["Renew software licenses", "IT", "2027-01-20", "High"])
    ws.append(["Update vendor contracts", "Legal", "2027-02-01", "Medium"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


DOC_FILES = {
    "agreement.pdf": (_pdf_bytes, "application/pdf"),
    "kickoff.docx": (_docx_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    "tracker.xlsx": (_xlsx_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    "requests.csv": (lambda: b"Request,Department,Deadline\nOrder new laptops,IT,2027-01-12\n"
                             b"Approve travel budget,Finance,2027-01-18\n", "text/csv"),
    "memo.txt": (lambda: b"Memo: Please complete the quarterly compliance training by January 31, 2027.\n"
                         b"Also review the updated expense policy.", "text/plain"),
}


@pytest.mark.parametrize("filename", list(DOC_FILES))
def test_document_upload_each_format(client, manager_headers, filename):
    builder, mime = DOC_FILES[filename]
    content = builder()
    res = client.post("/api/documents/upload", files=[("files", (filename, content, mime))],
                      headers=manager_headers)
    assert res.status_code == 201, res.text
    doc = res.json()["documents"][0]
    assert doc["status"] == "processed", doc
    assert doc["word_count"] > 0
    detail = client.get(f"/api/documents/{doc['id']}", headers=manager_headers).json()
    assert detail["extracted_text"]
    assert detail["summary"]
    download = client.get(f"/api/documents/{doc['id']}/download", headers=manager_headers)
    assert download.status_code == 200 and download.content == content


def test_document_validation_and_task_creation(client, manager_headers, admin_headers):
    bad = client.post("/api/documents/upload", files=[("files", ("evil.exe", b"MZ\x90\x00", "application/octet-stream"))],
                      headers=manager_headers)
    assert bad.status_code == 400
    fake_pdf = client.post("/api/documents/upload", files=[("files", ("fake.pdf", b"not a pdf at all", "application/pdf"))],
                           headers=manager_headers)
    assert fake_pdf.status_code == 400
    mixed = client.post("/api/documents/upload", files=[
        ("files", ("ok.txt", b"Please send the signed NDA to legal by 2027-03-01.", "text/plain")),
        ("files", ("bad.zip", b"PK\x03\x04", "application/zip")),
    ], data={"process_now": "false"}, headers=manager_headers)
    assert mixed.status_code == 201
    body = mixed.json()
    assert len(body["documents"]) == 1 and len(body["errors"]) == 1
    doc = body["documents"][0]
    assert doc["status"] == "uploaded"

    processed = client.post(f"/api/documents/{doc['id']}/process", headers=manager_headers)
    assert processed.status_code == 200 and processed.json()["document"]["status"] == "processed"
    tasks = client.post(f"/api/documents/{doc['id']}/create-tasks", json={"action_indexes": [0]},
                        headers=manager_headers).json()
    assert tasks["tasks_created"] == 1
    stats = client.get("/api/documents/stats", headers=manager_headers).json()
    assert stats["total"] >= 1 and ".pdf" in stats["allowed_extensions"]
    assert client.delete(f"/api/documents/{doc['id']}", headers=manager_headers).status_code == 200
    assert client.get(f"/api/documents/{doc['id']}", headers=admin_headers).status_code == 404


def test_document_drive_import(client, manager_headers):
    res = client.post("/api/documents/import-drive", headers=manager_headers)
    assert res.status_code == 200, res.text
    assert res.json()["imported"] >= 1
    again = client.post("/api/documents/import-drive", headers=manager_headers).json()
    assert again["imported"] == 0  # already imported files are not duplicated


def test_employee_document_permissions(client, employee_headers):
    up = client.post("/api/documents/upload", files=[("files", ("notes.txt", b"Team notes: update the wiki by Monday.",
                                                                "text/plain"))], headers=employee_headers)
    assert up.status_code == 201
    doc_id = up.json()["documents"][0]["id"]
    assert client.get(f"/api/documents/{doc_id}", headers=employee_headers).status_code == 200
    assert client.delete(f"/api/documents/{doc_id}", headers=employee_headers).status_code == 403


# --------------------------------------------------------------------------- workflows
def test_workflow_catalog_and_crud(client, manager_headers, employee_headers):
    catalog = client.get("/api/workflows/catalog", headers=manager_headers).json()
    keys = {s["key"] for s in catalog["step_types"]}
    assert {"analyze_emails", "send_email", "approval_gate"} <= keys
    workflows = client.get("/api/workflows", headers=manager_headers).json()
    assert len([w for w in workflows if w["is_builtin"]]) == 6

    spec = {"name": "Weekly ops digest", "trigger_type": "schedule", "schedule_interval_minutes": 60,
            "steps": [{"type": "score_priorities"},
                      {"type": "notify", "params": {"recipients": "managers", "title": "{scored} tasks scored"},
                       "condition": {"field": "scored", "op": "gt", "value": 0}}]}
    created = client.post("/api/workflows", json=spec, headers=manager_headers)
    assert created.status_code == 201, created.text
    wf = created.json()
    assert wf["next_run_at"] and wf["steps"][0]["id"] == "step_1"

    bad_type = {**spec, "steps": [{"type": "launch_rockets"}]}
    assert client.post("/api/workflows", json=bad_type, headers=manager_headers).status_code == 400
    bad_param = {**spec, "steps": [{"type": "notify", "params": {"recipients": "aliens"}}]}
    assert client.post("/api/workflows", json=bad_param, headers=manager_headers).status_code == 400
    bad_cond = {**spec, "conditions": [{"field": "x", "op": "explode"}]}
    assert client.post("/api/workflows", json=bad_cond, headers=manager_headers).status_code == 400
    assert client.post("/api/workflows", json={**spec, "trigger_type": "event"}, headers=manager_headers).status_code == 422
    assert client.post("/api/workflows", json=spec, headers=employee_headers).status_code == 403

    run = client.post(f"/api/workflows/{wf['id']}/run", json={}, headers=manager_headers)
    assert run.status_code == 202
    run_data = client.get(f"/api/workflows/runs/{run.json()['run']['id']}", headers=manager_headers).json()
    assert run_data["status"] == "completed"
    assert [s["status"] for s in run_data["step_results"]] == ["completed", "completed"]

    updated = client.put(f"/api/workflows/{wf['id']}", json={**spec, "name": "Weekly ops digest v2"},
                         headers=manager_headers)
    assert updated.json()["name"] == "Weekly ops digest v2"
    toggled = client.post(f"/api/workflows/{wf['id']}/toggle", headers=manager_headers).json()
    assert toggled["is_active"] is False
    detail = client.get(f"/api/workflows/{wf['id']}", headers=manager_headers).json()
    assert detail["stats"]["total_runs"] == 1 and detail["recent_runs"]
    assert client.delete(f"/api/workflows/{wf['id']}", headers=manager_headers).status_code == 200

    builtin = next(w for w in workflows if w["is_builtin"])
    assert client.delete(f"/api/workflows/{builtin['id']}", headers=manager_headers).status_code == 400


def test_workflow_approval_gate_pause_resume_cancel(client, manager_headers, admin_headers):
    spec = {"name": f"Gated flow {uuid.uuid4().hex[:4]}", "trigger_type": "manual",
            "steps": [{"type": "approval_gate", "params": {"title": "Approve the digest"}},
                      {"type": "run_monitoring"}]}
    wf = client.post("/api/workflows", json=spec, headers=manager_headers).json()
    run = client.post(f"/api/workflows/{wf['id']}/run", json={}, headers=manager_headers).json()["run"]
    run = client.get(f"/api/workflows/runs/{run['id']}", headers=manager_headers).json()
    assert run["status"] == "waiting_approval"

    paused = client.post(f"/api/workflows/runs/{run['id']}/pause", headers=manager_headers).json()
    assert paused["status"] == "paused"
    resumed = client.post(f"/api/workflows/runs/{run['id']}/resume", headers=manager_headers).json()
    assert resumed["status"] == "waiting_approval"

    approvals = client.get("/api/approvals", params={"status": "pending"}, headers=admin_headers).json()["items"]
    gate = next(a for a in approvals if a["workflow_run_id"] == run["id"])
    client.post(f"/api/approvals/{gate['id']}/approve", json={}, headers=admin_headers)
    finished = client.get(f"/api/workflows/runs/{run['id']}", headers=manager_headers).json()
    assert finished["status"] == "completed"
    assert client.post(f"/api/workflows/runs/{run['id']}/cancel", headers=manager_headers).status_code == 409

    run2 = client.post(f"/api/workflows/{wf['id']}/run", json={}, headers=manager_headers).json()["run"]
    cancelled = client.post(f"/api/workflows/runs/{run2['id']}/cancel", headers=manager_headers).json()
    assert cancelled["status"] == "cancelled"
    runs = client.get("/api/workflows/runs", params={"workflow_id": wf["id"]}, headers=manager_headers).json()
    assert runs["total"] == 2
    stats = client.get("/api/workflows/stats", headers=manager_headers).json()
    assert stats["runs_7d"] >= 2


# --------------------------------------------------------------------------- agents
def test_agent_control_center(client, manager_headers, employee_headers, admin_headers):
    agents = client.get("/api/agents", headers=employee_headers).json()
    assert {a["key"] for a in agents} == {"manager", "email", "document", "task", "priority", "workflow",
                                          "reporting", "monitoring"}
    assert all("assigned_work" in a for a in agents)

    run = client.post("/api/agents/priority/run", json={}, headers=manager_headers)
    assert run.status_code == 200 and run.json()["agent"] == "priority"
    assert client.post("/api/agents/priority/run", json={}, headers=employee_headers).status_code == 403
    assert client.post("/api/agents/task/run", json={"payload": {"action": "drop_tables"}},
                       headers=manager_headers).status_code == 400
    assert client.post("/api/agents/email/run", json={"payload": {"evil": 1}}, headers=manager_headers).status_code == 400

    paused = client.post("/api/agents/priority/pause", headers=manager_headers).json()
    assert paused["enabled"] is False and paused["status"] == "paused"
    blocked = client.post("/api/agents/priority/run", json={}, headers=manager_headers)
    assert blocked.status_code == 409
    enabled = client.post("/api/agents/priority/enable", headers=manager_headers).json()
    assert enabled["enabled"] is True

    history = client.get("/api/agents/priority/history", headers=manager_headers).json()
    statuses = {h["status"] for h in history["items"]}
    assert {"success", "skipped"} <= statuses
    assert client.get("/api/agents/unknown", headers=manager_headers).status_code == 404

    orchestrated = client.post("/api/agents/manager/orchestrate", json={"goal": "health_check"},
                               headers=manager_headers)
    assert orchestrated.status_code == 200
    assert orchestrated.json()["plan"] == ["monitoring"]

    status = client.get("/api/agents/ai/status", headers=manager_headers).json()
    assert status["provider"] == "mock"
    assert {p["name"] for p in status["providers"]} == {"mock", "anthropic", "openai", "ollama"}
    assert client.post("/api/agents/ai/test", headers=manager_headers).status_code == 403
    test = client.post("/api/agents/ai/test", headers=admin_headers).json()
    assert test["ok"] is True and test["provider"] == "mock"


# --------------------------------------------------------------------------- reports & monitoring
def test_reports_and_exports(client, manager_headers, employee_headers):
    overview = client.get("/api/reports/overview", params={"period": "monthly"}, headers=manager_headers).json()
    assert overview["period"] == "monthly" and len(overview["trend"]["labels"]) == 30
    assert client.get("/api/reports/overview", params={"period": "yearly"}, headers=manager_headers).status_code == 422
    for section in ("departments", "employees", "agents"):
        res = client.get(f"/api/reports/{section}", params={"period": "weekly"}, headers=manager_headers)
        assert res.status_code == 200 and isinstance(res.json(), list)
    assert "workflows" in client.get("/api/reports/workflows", headers=manager_headers).json()

    me = client.get("/api/auth/me", headers=employee_headers).json()
    emp_rows = client.get("/api/reports/employees", headers=employee_headers).json()
    assert all(r["user_id"] == me["id"] for r in emp_rows)

    pdf = client.get("/api/reports/export", params={"period": "weekly", "format": "pdf"}, headers=manager_headers)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    csv_res = client.get("/api/reports/export", params={"period": "daily", "format": "csv"}, headers=manager_headers)
    assert csv_res.status_code == 200 and "DEPARTMENT PERFORMANCE" in csv_res.text
    assert client.get("/api/reports/export", headers=employee_headers).status_code == 403

    generated = client.post("/api/reports/generate", json={"report_type": "department"}, headers=manager_headers)
    assert generated.status_code == 201, generated.text
    report = generated.json()["report"]
    assert report["narrative"]["headline"]
    saved = client.get("/api/reports/saved", headers=manager_headers).json()
    assert any(r["id"] == report["id"] for r in saved["items"])
    saved_pdf = client.get(f"/api/reports/saved/{report['id']}/export", params={"format": "pdf"},
                           headers=manager_headers)
    assert saved_pdf.content.startswith(b"%PDF")
    assert client.delete(f"/api/reports/saved/{report['id']}", headers=manager_headers).status_code == 200


def test_monitoring_endpoints(client, manager_headers):
    run = client.post("/api/monitoring/run", headers=manager_headers)
    assert run.status_code == 200 and 0 <= run.json()["health_score"] <= 100
    status = client.get("/api/monitoring/status", headers=manager_headers).json()
    assert status["last_check"]["health_score"] == run.json()["health_score"]
    assert "open_tasks" in status["live_metrics"]
    assert "running" in status["scheduler"]


# --------------------------------------------------------------------------- notifications & logs
def test_notifications(client, manager_headers):
    listing = client.get("/api/notifications", headers=manager_headers).json()
    assert listing["total"] > 0
    first = listing["items"][0]
    read = client.post(f"/api/notifications/{first['id']}/read", headers=manager_headers).json()
    assert read["is_read"] is True
    client.post("/api/notifications/read-all", headers=manager_headers)
    assert client.get("/api/notifications/unread-count", headers=manager_headers).json()["unread"] == 0
    assert client.delete(f"/api/notifications/{first['id']}", headers=manager_headers).status_code == 200
    assert client.post(f"/api/notifications/{first['id']}/read", headers=manager_headers).status_code == 404


def test_logs_filters_and_export(client, admin_headers, employee_headers):
    logs = client.get("/api/logs", params={"actor_type": "agent", "page_size": 10}, headers=admin_headers).json()
    assert logs["total"] > 0 and all(l["actor_type"] == "agent" for l in logs["items"])
    failed = client.get("/api/logs", params={"status": "failed,skipped"}, headers=admin_headers).json()
    assert all(l["status"] in ("failed", "skipped") for l in failed["items"])
    facets = client.get("/api/logs/facets", headers=admin_headers).json()
    assert "agent" in facets["actor_types"]
    export = client.get("/api/logs/export", params={"days": 7}, headers=admin_headers)
    assert export.status_code == 200 and "Timestamp (UTC)" in export.text
    assert client.get("/api/logs", headers=employee_headers).status_code == 403


# --------------------------------------------------------------------------- settings & integrations
def test_settings(client, admin_headers, manager_headers):
    settings = client.get("/api/settings", headers=manager_headers).json()
    assert settings["settings"]["ai.provider"]["value"] == "mock"
    assert client.put("/api/settings", json={"values": {"tasks.reminder_hours": 12}},
                      headers=manager_headers).status_code == 403
    saved = client.put("/api/settings", json={"values": {"tasks.reminder_hours": 12}}, headers=admin_headers)
    assert saved.status_code == 200
    assert saved.json()["settings"]["tasks.reminder_hours"]["value"] == 12
    bad = client.put("/api/settings", json={"values": {"ai.provider": "skynet"}}, headers=admin_headers)
    assert bad.status_code == 400
    unknown = client.put("/api/settings", json={"values": {"nope.key": 1}}, headers=admin_headers)
    assert unknown.status_code == 400
    info = client.get("/api/settings/system-info", headers=admin_headers).json()
    assert info["database"] == "SQLite" and "scheduler" in info
    tick = client.post("/api/settings/scheduler/run", headers=admin_headers)
    assert tick.status_code == 200 and "summary" in tick.json()


def test_integrations_lifecycle(client, admin_headers, manager_headers):
    listing = client.get("/api/integrations", headers=manager_headers).json()
    providers = {i["provider"]: i for i in listing}
    assert set(providers) == {"gmail", "outlook", "google_drive", "google_calendar"}
    assert all(i["access_mode"] == "read_only" for i in listing)
    assert client.post("/api/integrations/outlook/connect", json={"mode": "mock"},
                       headers=manager_headers).status_code == 403

    live = client.post("/api/integrations/outlook/connect", json={"mode": "live"}, headers=admin_headers)
    assert live.status_code == 400 and "not configured" in live.json()["detail"]
    mock = client.post("/api/integrations/outlook/connect", json={"mode": "mock"}, headers=admin_headers).json()
    assert mock["integration"]["status"] == "connected"
    sync = client.post("/api/integrations/outlook/sync", headers=admin_headers)
    assert sync.status_code == 200, sync.text
    mode = client.patch("/api/integrations/outlook", json={"access_mode": "read_write"}, headers=admin_headers).json()
    assert mode["integration"]["access_mode"] == "read_write"
    assert client.patch("/api/integrations/outlook", json={"access_mode": "admin"},
                        headers=admin_headers).status_code == 422
    disconnected = client.post("/api/integrations/outlook/disconnect", headers=admin_headers).json()
    assert disconnected["integration"]["status"] == "disconnected"
    assert client.post("/api/integrations/outlook/sync", headers=admin_headers).status_code == 400
    assert client.post("/api/integrations/myspace/connect", json={"mode": "mock"},
                       headers=admin_headers).status_code == 400

    events = client.get("/api/integrations/google_calendar/events", headers=manager_headers)
    assert events.status_code == 200 and isinstance(events.json()["events"], list)

    callback = client.get("/api/integrations/gmail/callback", params={"code": "abc", "state": "forged"},
                          follow_redirects=False)
    assert callback.status_code in (302, 307)
    assert "status=error" in callback.headers["location"]


def test_approvals_listing_and_employee_scope(client, manager_headers, employee_headers):
    stats = client.get("/api/approvals/stats", headers=manager_headers).json()
    assert stats["total"] >= 1 and stats["can_decide"] is True
    listing = client.get("/api/approvals", params={"status": "approved,rejected"}, headers=manager_headers).json()
    assert all(a["status"] in ("approved", "rejected") for a in listing["items"])
    emp = client.get("/api/approvals", headers=employee_headers).json()
    me = client.get("/api/auth/me", headers=employee_headers).json()
    assert all((a["requested_by_user"] or {}).get("id") == me["id"] for a in emp["items"])
    assert client.get("/api/approvals/stats", headers=employee_headers).json()["can_decide"] is False
    if listing["items"]:
        assert client.post(f"/api/approvals/{listing['items'][0]['id']}/approve", json={},
                           headers=employee_headers).status_code == 403


def test_openapi_and_static_frontend(client):
    assert client.get("/api/health").json()["status"] == "ok"
    spec = client.get("/api/openapi.json").json()
    assert "/api/tasks" in spec["paths"]
