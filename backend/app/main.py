"""AI Business Ops FastAPI application entry point."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.responses import Response
from starlette.types import Scope

from app.api import (agents, approvals, auth, dashboard, documents, emails, logs, notifications, reports, search,
                     settings as settings_api, tasks, users, workflows)
from app.core.config import settings
from app.database.seed import seed_all
from app.database.session import SessionLocal, init_db
from app.services.scheduler import scheduler

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("bizops")


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    with SessionLocal() as db:
        seed_all(db)
    if settings.SCHEDULER_ENABLED:
        await scheduler.start()
    logger.info("%s %s started (env=%s)", settings.APP_NAME, settings.VERSION, settings.ENV)
    try:
        yield
    finally:
        await scheduler.stop()


app = FastAPI(
    title=f"{settings.APP_NAME} API",
    description=settings.APP_TAGLINE,
    version=settings.VERSION,
    lifespan=lifespan,
    docs_url="/docs",
    openapi_url="/api/openapi.json",
    redoc_url=None,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    errors = []
    for err in exc.errors():
        location = ".".join(str(p) for p in err.get("loc", []) if p not in ("body", "query", "path"))
        message = str(err.get("msg", "Invalid value")).removeprefix("Value error, ")
        errors.append({"field": location, "message": message})
    summary = "; ".join(f"{e['field']}: {e['message']}" if e["field"] else e["message"] for e in errors)
    return JSONResponse(status_code=422, content={"detail": summary or "Validation error", "errors": errors})


@app.exception_handler(Exception)
async def unhandled_exception_handler(_: Request, exc: Exception) -> JSONResponse:
    if isinstance(exc, HTTPException):
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
    logger.exception("Unhandled error: %s", exc)
    return JSONResponse(status_code=500, content={"detail": "Internal server error. The incident has been logged."})


API_PREFIX = "/api"
for router in (auth.router, users.router, dashboard.router, agents.router, emails.router, documents.router,
               tasks.router, workflows.router, approvals.router, reports.router, notifications.router, logs.router,
               settings_api.router, search.router):
    app.include_router(router, prefix=API_PREFIX)


@app.get(f"{API_PREFIX}/health", tags=["system"])
def health() -> dict:
    return {"status": "ok", "app": settings.APP_NAME, "version": settings.VERSION}


@app.get(f"{API_PREFIX}/docs", include_in_schema=False)
def legacy_docs() -> RedirectResponse:
    return RedirectResponse("/docs")


class FrontendFiles(StaticFiles):
    """Static frontend served with "Cache-Control: no-cache": browsers revalidate (a cheap 304 when unchanged),
    so an updated page or script is used on the next load instead of a stale cached copy."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        response.headers.setdefault("Cache-Control", "no-cache")
        return response


if settings.FRONTEND_DIR.exists():
    app.mount("/", FrontendFiles(directory=str(settings.FRONTEND_DIR), html=True), name="frontend")
