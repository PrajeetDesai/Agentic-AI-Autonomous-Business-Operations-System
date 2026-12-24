"""Test configuration: isolated temporary database, synchronous workflows, mock AI."""
from __future__ import annotations

import atexit
import os
import shutil
import tempfile
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="opspilot-tests-"))
os.environ.update({
    "OPSPILOT_ENV": "test",
    "OPSPILOT_DATA_DIR": str(_TMP),
    "OPSPILOT_DATABASE_URL": f"sqlite:///{(_TMP / 'test.db').as_posix()}",
    "OPSPILOT_SCHEDULER_ENABLED": "false",
    "OPSPILOT_WORKFLOW_ASYNC": "false",
    "OPSPILOT_SEED_DEMO_DATA": "true",
    "OPSPILOT_SECRET_KEY": "opspilot-test-secret-key-0123456789abcdefghijklmnop",
    "OPSPILOT_DEMO_PASSWORD": "OpsPilot@123",
    "AI_PROVIDER": "mock",
})
atexit.register(shutil.rmtree, _TMP, True)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.database.session import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402

DEMO_PASSWORD = "OpsPilot@123"


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as test_client:
        yield test_client


def login_headers(client: TestClient, email: str, password: str = DEMO_PASSWORD) -> dict[str, str]:
    response = client.post("/api/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture(scope="session")
def admin_headers(client):
    return login_headers(client, "admin@opspilot.local")


@pytest.fixture(scope="session")
def manager_headers(client):
    return login_headers(client, "manager@opspilot.local")


@pytest.fixture(scope="session")
def employee_headers(client):
    return login_headers(client, "employee@opspilot.local")


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
