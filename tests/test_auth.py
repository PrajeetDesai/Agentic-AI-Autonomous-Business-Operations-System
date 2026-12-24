"""Authentication, JWT and role-based permission tests."""
from __future__ import annotations

import uuid

from tests.conftest import login_headers


def test_health(client):
    assert client.get("/api/health").json()["status"] == "ok"


def test_login_returns_token_and_permissions(client):
    response = client.post("/api/auth/login", json={"email": "admin@opspilot.local", "password": "OpsPilot@123"})
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["user"]["role"] == "admin"
    assert "settings:manage" in body["user"]["permissions"]


def test_login_rejects_bad_password(client):
    response = client.post("/api/auth/login", json={"email": "admin@opspilot.local", "password": "wrong-pass1"})
    assert response.status_code == 401


def test_login_lockout_after_repeated_failures(client):
    email = f"locked-{uuid.uuid4().hex[:6]}@example.com"
    for _ in range(5):
        assert client.post("/api/auth/login", json={"email": email, "password": "nope12345"}).status_code == 401
    assert client.post("/api/auth/login", json={"email": email, "password": "nope12345"}).status_code == 429


def test_register_creates_employee(client):
    email = f"new-{uuid.uuid4().hex[:8]}@example.com"
    config = client.get("/api/auth/config").json()
    assert config["allow_registration"] is True and config["departments"]
    response = client.post("/api/auth/register", json={
        "email": email, "full_name": "New Person", "password": "Secure123",
        "department_id": config["departments"][0]["id"],
    })
    assert response.status_code == 201, response.text
    assert response.json()["user"]["role"] == "employee"
    # duplicate registration is rejected
    dup = client.post("/api/auth/register", json={"email": email, "full_name": "Again", "password": "Secure123"})
    assert dup.status_code == 409


def test_register_validates_input(client):
    response = client.post("/api/auth/register", json={"email": "not-an-email", "full_name": "X", "password": "short"})
    assert response.status_code == 422
    assert "errors" in response.json()


def test_me_requires_valid_token(client, employee_headers):
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": "Bearer garbage"}).status_code == 401
    me = client.get("/api/auth/me", headers=employee_headers).json()
    assert me["role"] == "employee"
    assert "users:manage" not in me["permissions"]


def test_role_permissions_enforced(client, admin_headers, manager_headers, employee_headers):
    assert client.get("/api/users", headers=admin_headers).status_code == 200
    assert client.get("/api/users", headers=manager_headers).status_code == 200
    assert client.get("/api/users", headers=employee_headers).status_code == 403
    new_user = {"email": f"u-{uuid.uuid4().hex[:6]}@example.com", "full_name": "Temp User",
                "password": "Passw0rd!", "role": "manager"}
    assert client.post("/api/users", json=new_user, headers=manager_headers).status_code == 403
    created = client.post("/api/users", json=new_user, headers=admin_headers)
    assert created.status_code == 201
    assert created.json()["role"] == "manager"


def test_profile_update_and_password_change(client):
    email = f"pw-{uuid.uuid4().hex[:6]}@example.com"
    client.post("/api/auth/register", json={"email": email, "full_name": "Pw User", "password": "Original1"})
    headers = login_headers(client, email, "Original1")
    assert client.put("/api/auth/me", json={"job_title": "Analyst"}, headers=headers).json()["job_title"] == "Analyst"
    bad = client.post("/api/auth/change-password", json={"current_password": "wrong", "new_password": "Changed22"},
                      headers=headers)
    assert bad.status_code == 400
    ok = client.post("/api/auth/change-password", json={"current_password": "Original1", "new_password": "Changed22"},
                     headers=headers)
    assert ok.status_code == 200
    login_headers(client, email, "Changed22")


def test_department_management(client, admin_headers, employee_headers):
    name = f"Dept {uuid.uuid4().hex[:5]}"
    assert client.post("/api/departments", json={"name": name}, headers=employee_headers).status_code == 403
    created = client.post("/api/departments", json={"name": name, "description": "Test"}, headers=admin_headers)
    assert created.status_code == 201
    dept_id = created.json()["id"]
    listed = client.get("/api/departments", headers=employee_headers).json()
    assert any(d["id"] == dept_id for d in listed)
    assert client.delete(f"/api/departments/{dept_id}", headers=admin_headers).status_code == 200


def test_admin_cannot_demote_self(client, admin_headers):
    me = client.get("/api/auth/me", headers=admin_headers).json()
    response = client.patch(f"/api/users/{me['id']}", json={"role": "employee"}, headers=admin_headers)
    assert response.status_code == 400
