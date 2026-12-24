"""Frontend ↔ backend contract: every API call and in-app link in the SPA must resolve to a real route."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.main import app

FRONTEND = Path(__file__).resolve().parents[1] / "frontend"
JS_FILES = sorted((FRONTEND / "js").rglob("*.js"))
BACKEND = Path(__file__).resolve().parents[1] / "backend" / "app"

METHODS = {"get": "get", "publicGet": "get", "download": "get", "post": "post", "publicPost": "post", "upload": "post",
           "put": "put", "patch": "patch", "del": "delete"}
# api.<method>("literal") or api.<method>(`template ${expr}`)
CALL_RE = re.compile(r"\bapi\.(get|publicGet|download|post|publicPost|upload|put|patch|del)\(\s*([\"'`])(/[^\"'`]*)\2")
HASH_RE = re.compile(r"#/([a-z]+)")


def _segments(path: str) -> list[str]:
    path = re.sub(r"\$\{[^}]*\}", "{param}", path.split("?", 1)[0])
    return [s for s in path.strip("/").split("/") if s]


def _api_routes() -> list[tuple[str, list[str]]]:
    routes = []
    for path, operations in app.openapi()["paths"].items():
        assert path.startswith("/api/"), path
        for method in operations:
            routes.append((method, _segments(path[len("/api"):])))
    return routes


def _matches(call: list[str], route: list[str]) -> bool:
    if len(call) != len(route):
        return False
    return all(c == r or c == "{param}" or (r.startswith("{") and r.endswith("}")) for c, r in zip(call, route))


def _frontend_calls() -> list[tuple[str, str, str]]:
    calls = []
    for file in JS_FILES:
        for method, _, path in CALL_RE.findall(file.read_text(encoding="utf-8")):
            calls.append((file.name, METHODS[method], path))
    return calls


def test_frontend_makes_api_calls():
    calls = _frontend_calls()
    pages = {name for name, _, _ in calls}
    assert len(calls) > 100
    for page in ("dashboard.js", "agents.js", "emails.js", "documents.js", "tasks.js", "workflows.js", "approvals.js",
                 "reports.js", "logs.js", "settings.js", "app.js", "login.js"):
        assert page in pages, f"{page} makes no API calls"


@pytest.mark.parametrize("file,method,path", _frontend_calls())
def test_frontend_call_has_backend_route(file, method, path):
    call = _segments(path)
    candidates = [r for m, r in _api_routes() if m == method]
    assert any(_matches(call, route) for route in candidates), f"{file}: {method.upper()} {path} has no backend route"


def _page_keys() -> set[str]:
    app_js = (FRONTEND / "js" / "app.js").read_text(encoding="utf-8")
    return set(re.findall(r'\{ key: "([a-z]+)", label:', app_js))


def test_every_page_has_a_module_and_script_tag():
    keys = _page_keys()
    assert keys == {"dashboard", "agents", "emails", "documents", "tasks", "workflows", "approvals", "reports", "logs", "settings"}
    shell = (FRONTEND / "app.html").read_text(encoding="utf-8")
    for key in keys:
        module = FRONTEND / "js" / "pages" / f"{key}.js"
        assert module.exists(), module
        assert f"window.OpsPilot.pages.{key} =" in module.read_text(encoding="utf-8")
        assert f'src="js/pages/{key}.js"' in shell


def test_in_app_links_point_to_existing_pages():
    keys = _page_keys()
    sources = list(JS_FILES) + sorted(BACKEND.rglob("*.py"))
    for file in sources:
        for page in HASH_RE.findall(file.read_text(encoding="utf-8")):
            assert page in keys, f"{file.name} links to unknown page #/{page}"


@pytest.mark.parametrize("path,content_type", [
    ("/", "text/html"), ("/index.html", "text/html"), ("/app.html", "text/html"), ("/css/main.css", "text/css"),
    ("/js/api.js", "javascript"), ("/js/pages/settings.js", "javascript"), ("/vendor/chart.umd.min.js", "javascript"),
])
def test_static_frontend_is_served(client, path, content_type):
    response = client.get(path)
    assert response.status_code == 200
    assert content_type in response.headers["content-type"]


def test_api_404_is_json_not_spa(client):
    response = client.get("/api/does-not-exist")
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/json")
