"""Final hardening checks: duplicate-run prevention, token validation, secrets at rest, docs/CORS and query budgets."""
from __future__ import annotations

from datetime import timedelta

import jwt
from sqlalchemy import event, select

from app.core.config import settings
from app.database.models import ExecutionLog, IntegrationConnection, User, Workflow, WorkflowRun
from app.database.session import engine as db_engine
from app.database.session import utcnow
from app.services.scheduler import scheduler
from app.workflows import events


def _workflow(db, name):
    return db.scalar(select(Workflow).where(Workflow.name == name))


def test_manual_run_refused_while_one_is_in_progress(client, manager_headers, db):
    wf = _workflow(db, "Automatic Task Assignment")
    blocker = WorkflowRun(workflow_id=wf.id, status="running", trigger_source="manual", context={}, step_results=[])
    db.add(blocker)
    db.commit()
    try:
        r = client.post(f"/api/workflows/{wf.id}/run", json={"context": {}}, headers=manager_headers)
        assert r.status_code == 409 and f"#{blocker.id}" in r.json()["detail"]
    finally:
        blocker.status = "cancelled"
        db.commit()
    assert client.post(f"/api/workflows/{wf.id}/run", json={"context": {}}, headers=manager_headers).status_code == 202


def test_identical_event_is_deduplicated_while_active(db):
    wf = _workflow(db, "Automatic Task Assignment")
    payload = {"task_ids": [999_001], "task_count": 1, "unassigned_count": 1, "source": "manual"}
    active = WorkflowRun(workflow_id=wf.id, status="waiting_approval", trigger_source="event", step_results=[],
                         context={"trigger": {"event": "task.created", **payload}, **payload})
    db.add(active)
    db.commit()
    try:
        assert events.emit(db, "task.created", payload) == []
        assert db.scalar(select(ExecutionLog.id).where(ExecutionLog.action == "workflow.trigger_deduplicated"))
        different = events.emit(db, "task.created", {**payload, "task_ids": [999_002]})
        assert len(different) == 1
    finally:
        active.status = "cancelled"
        db.commit()


def test_scheduler_pass_is_not_reentrant():
    scheduler._tick_lock.acquire()
    try:
        assert scheduler.tick() == {"skipped": "A scheduler pass is already in progress"}
    finally:
        scheduler._tick_lock.release()
    assert "skipped" not in scheduler.tick()


def test_tampered_and_expired_tokens_rejected(client, admin_headers):
    token = admin_headers["Authorization"].split()[1]
    claims = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])
    forged = jwt.encode({**claims, "role": "admin"}, "not-the-server-secret-but-long-enough-key", algorithm="HS256")
    expired = jwt.encode({**claims, "exp": utcnow() - timedelta(minutes=1)}, settings.SECRET_KEY, algorithm="HS256")
    unsigned = jwt.encode(claims, "", algorithm="none")
    for bad in (forged, expired, unsigned, token[:-4] + "abcd"):
        assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {bad}"}).status_code == 401


def test_passwords_hashed_and_tokens_encrypted_at_rest(db):
    user = db.scalar(select(User).where(User.email == "admin@opspilot.local"))
    assert user.hashed_password.startswith("$2") and "OpsPilot" not in user.hashed_password
    for conn in db.scalars(select(IntegrationConnection)):
        for column in ("access_token_enc", "refresh_token_enc"):
            value = getattr(conn, column, None)
            assert not value or not value.startswith(("ya29.", "eyJ"))  # never stored as raw provider tokens


def test_docs_and_cors_for_separate_frontend(client):
    assert client.get("/docs").status_code == 200
    assert client.get("/api/docs", follow_redirects=False).headers["location"] == "/docs"
    preflight = client.options("/api/auth/login", headers={"Origin": "http://localhost:5173",
                                                           "Access-Control-Request-Method": "POST"})
    assert preflight.headers.get("access-control-allow-origin") == "http://localhost:5173"
    evil = client.options("/api/auth/login", headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "POST"})
    assert "access-control-allow-origin" not in evil.headers


def test_frontend_files_are_revalidated(client):
    """Updated pages and scripts must reach the browser on the next load, not a stale heuristic-cached copy."""
    script = client.get("/js/pages/documents.js")
    assert script.status_code == 200 and script.headers["cache-control"] == "no-cache"
    assert client.get("/").headers["cache-control"] == "no-cache"
    unchanged = client.get("/js/pages/documents.js", headers={"If-None-Match": script.headers["etag"]})
    assert unchanged.status_code == 304


def test_list_endpoints_stay_within_query_budget(client, admin_headers):
    count = [0]

    def counter(*_args, **_kwargs):
        count[0] += 1

    event.listen(db_engine, "before_cursor_execute", counter)
    try:
        for path, budget in (("/api/tasks/board", 20), ("/api/tasks?page_size=100", 15), ("/api/workflows/runs", 10),
                             ("/api/approvals", 10), ("/api/logs", 10)):
            count[0] = 0
            assert client.get(path, headers=admin_headers).status_code == 200
            assert count[0] <= budget, f"{path} ran {count[0]} queries"
    finally:
        event.remove(db_engine, "before_cursor_execute", counter)
