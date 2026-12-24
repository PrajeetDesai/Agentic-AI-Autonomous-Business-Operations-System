"""Background scheduler: scheduled workflows, retries, queued runs, monitoring and autopilot cycles."""
from __future__ import annotations

import asyncio
import logging
import threading
from datetime import datetime, timedelta
from typing import Any, Optional

from app.core.config import settings
from app.database.session import SessionLocal, utcnow
from app.schemas.common import iso
from app.services import settings_service

logger = logging.getLogger("opspilot.scheduler")


class Scheduler:
    def __init__(self) -> None:
        self._task: Optional[asyncio.Task] = None
        self._stop = asyncio.Event()
        self.started_at: Optional[datetime] = None
        self.last_tick_at: Optional[datetime] = None
        self.tick_count = 0
        self.last_monitoring_at: Optional[datetime] = None
        self.last_autopilot_at: Optional[datetime] = None
        self.last_error: Optional[str] = None

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    async def start(self) -> None:
        if self.running:
            return
        self._stop = asyncio.Event()
        self.started_at = utcnow()
        self._task = asyncio.create_task(self._loop(), name="opspilot-scheduler")
        logger.info("Scheduler started (interval %ss)", settings.SCHEDULER_INTERVAL_SECONDS)

    async def stop(self) -> None:
        task = self._task
        if task is None or task.done():
            return
        self._stop.set()
        try:
            await asyncio.wait_for(task, timeout=10)
        except asyncio.TimeoutError:  # pragma: no cover
            task.cancel()
        logger.info("Scheduler stopped")

    async def _loop(self) -> None:
        await asyncio.sleep(3)  # let startup finish
        while not self._stop.is_set():
            try:
                await asyncio.to_thread(self.tick)
            except Exception as exc:  # pragma: no cover - keep the loop alive
                self.last_error = str(exc)
                logger.exception("Scheduler tick failed")
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=settings.SCHEDULER_INTERVAL_SECONDS)
            except asyncio.TimeoutError:
                pass

    _tick_lock = threading.Lock()

    def tick(self) -> dict[str, Any]:
        """Run one pass unless another pass (loop or manual trigger) is already in progress."""
        if not self._tick_lock.acquire(blocking=False):
            return {"skipped": "A scheduler pass is already in progress"}
        try:
            return self._tick()
        finally:
            self._tick_lock.release()

    def _tick(self) -> dict[str, Any]:
        """One scheduler pass. Safe to call directly (used by tests and the admin 'run now' action)."""
        from app.agents.base import AgentContext, AgentError
        from app.agents.registry import get_agent
        from app.workflows import engine

        now = utcnow()
        summary: dict[str, Any] = {}
        with SessionLocal() as db:
            for name, job in (("scheduled", engine.run_due_schedules), ("retries", engine.process_due_retries),
                              ("queued", engine.process_queued)):
                try:
                    summary[name] = job(db)
                except Exception as exc:
                    db.rollback()
                    self.last_error = f"{name}: {exc}"
                    logger.exception("Scheduler job %s failed", name)

            interval = settings_service.get_setting(db, "monitoring.interval_minutes")
            if self.last_monitoring_at is None or now - self.last_monitoring_at >= timedelta(minutes=interval):
                self.last_monitoring_at = now
                try:
                    result = get_agent("monitoring").run(db, {}, AgentContext(triggered_by="scheduler"))
                    summary["monitoring"] = result.get("health_score")
                except AgentError as exc:
                    summary["monitoring"] = str(exc)

            if settings_service.get_setting(db, "automation.autopilot_enabled"):
                every = settings_service.get_setting(db, "automation.autopilot_interval_minutes")
                if self.last_autopilot_at is None or now - self.last_autopilot_at >= timedelta(minutes=every):
                    self.last_autopilot_at = now
                    try:
                        result = get_agent("manager").run(db, {"goal": "full_cycle"},
                                                          AgentContext(triggered_by="scheduler"))
                        summary["autopilot"] = result.get("summary")
                    except AgentError as exc:
                        summary["autopilot"] = str(exc)
        self.last_tick_at = now
        self.tick_count += 1
        return summary

    def status(self) -> dict[str, Any]:
        return {
            "enabled": settings.SCHEDULER_ENABLED,
            "running": self.running,
            "interval_seconds": settings.SCHEDULER_INTERVAL_SECONDS,
            "started_at": iso(self.started_at),
            "last_tick_at": iso(self.last_tick_at),
            "tick_count": self.tick_count,
            "last_monitoring_at": iso(self.last_monitoring_at),
            "last_autopilot_at": iso(self.last_autopilot_at),
            "last_error": self.last_error,
        }


scheduler = Scheduler()
