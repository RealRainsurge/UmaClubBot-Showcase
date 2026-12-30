"""Runtime health, readiness, and lightweight service metrics."""

import asyncio
import os
import threading
import time
from collections import Counter
from datetime import datetime, timezone

from aiohttp import web

from .observability import get_logger, log_event


LOGGER = get_logger("umaclubbot.operations")


def _utc_now_string():
    return datetime.now(timezone.utc).isoformat()


def _safe_environment_name():
    value = os.environ.get("UMACLUB_ENVIRONMENT", "development").strip().lower()
    if value not in {"development", "test", "staging", "production"}:
        return "unknown"
    return value


def _release_name():
    return (
        os.environ.get("UMACLUB_RELEASE")
        or os.environ.get("RENDER_GIT_COMMIT")
        or "unversioned"
    )


def _health_port():
    for name in ("PORT", "UMACLUB_HEALTH_PORT"):
        try:
            value = int(os.environ.get(name, "0"))
        except ValueError:
            continue
        if value > 0:
            return value
    return 0


class RuntimeHealth:
    def __init__(self):
        self._lock = threading.RLock()
        self.started_monotonic = time.monotonic()
        self.started_at = _utc_now_string()
        self.database_ready = False
        self.database_schema_version = None
        self.discord_ready = False
        self._discord_initialized = False
        self.shutting_down = False
        self.last_error_at = None
        self.job_results = Counter()
        self.job_last_completed = {}

    def mark_database_ready(self, schema_version):
        with self._lock:
            self.database_ready = True
            self.database_schema_version = int(schema_version)

    def mark_database_probe_success(self):
        """Recover only after the database schema was initialized at startup."""
        with self._lock:
            self.database_ready = self.database_schema_version is not None

    def mark_database_unavailable(self):
        with self._lock:
            self.database_ready = False
            self.last_error_at = _utc_now_string()

    def mark_discord_ready(self):
        with self._lock:
            if not self.shutting_down:
                self.discord_ready = True
                self._discord_initialized = True

    def mark_discord_resumed(self):
        """A resumed gateway session need not emit another on_ready event."""
        with self._lock:
            if not self._discord_initialized or self.shutting_down:
                return False
            self.discord_ready = True
            return True

    def mark_discord_unavailable(self):
        with self._lock:
            self.discord_ready = False

    def mark_shutting_down(self):
        with self._lock:
            self.shutting_down = True
            self.discord_ready = False

    def record_job(self, job_name, success):
        result = "success" if success else "failure"
        with self._lock:
            self.job_results[(str(job_name), result)] += 1
            self.job_last_completed[str(job_name)] = {
                "result": result,
                "completed_at": _utc_now_string(),
            }
            if not success:
                self.last_error_at = _utc_now_string()

    def snapshot(self):
        with self._lock:
            ready = (
                self.database_ready
                and self.discord_ready
                and not self.shutting_down
            )
            return {
                "status": "ready" if ready else "not_ready",
                "environment": _safe_environment_name(),
                "release": _release_name(),
                "started_at": self.started_at,
                "uptime_seconds": round(
                    time.monotonic() - self.started_monotonic,
                    3,
                ),
                "database_ready": self.database_ready,
                "database_schema_version": self.database_schema_version,
                "discord_ready": self.discord_ready,
                "shutting_down": self.shutting_down,
                "last_error_at": self.last_error_at,
                "jobs": dict(self.job_last_completed),
            }

    def prometheus_metrics(self):
        snapshot = self.snapshot()
        lines = [
            "# HELP umaclubbot_ready Whether the service is ready for work.",
            "# TYPE umaclubbot_ready gauge",
            f"umaclubbot_ready {1 if snapshot['status'] == 'ready' else 0}",
            "# HELP umaclubbot_uptime_seconds Process uptime in seconds.",
            "# TYPE umaclubbot_uptime_seconds gauge",
            f"umaclubbot_uptime_seconds {snapshot['uptime_seconds']}",
            "# HELP umaclubbot_job_runs_total Completed background jobs.",
            "# TYPE umaclubbot_job_runs_total counter",
        ]
        with self._lock:
            for (job_name, result), count in sorted(self.job_results.items()):
                safe_job = job_name.replace('"', "")
                lines.append(
                    "umaclubbot_job_runs_total"
                    f'{{job="{safe_job}",result="{result}"}} {count}'
                )
        return "\n".join(lines) + "\n"


runtime_health = RuntimeHealth()


def probe_database():
    from .database import connect_database

    connection = connect_database()
    try:
        row = connection.execute("SELECT 1").fetchone()
        return row is not None
    finally:
        connection.close()


class HealthServer:
    def __init__(self, *, probe_timeout_seconds=2.0):
        self.runner = None
        self.site = None
        self._probe_timeout_seconds = probe_timeout_seconds
        self._probe_task = None

    async def _check_database(self):
        try:
            database_ok = await asyncio.to_thread(probe_database)
        except Exception:
            database_ok = False
        if database_ok:
            runtime_health.mark_database_probe_success()
        else:
            runtime_health.mark_database_unavailable()
            log_event(LOGGER, "database_readiness_failed", level=40)
        return database_ok

    @property
    def enabled(self):
        return _health_port() > 0

    async def _live(self, _request):
        snapshot = runtime_health.snapshot()
        status = 503 if snapshot["shutting_down"] else 200
        return web.json_response(
            {
                "status": "stopping" if status == 503 else "alive",
                "release": snapshot["release"],
                "uptime_seconds": snapshot["uptime_seconds"],
            },
            status=status,
        )

    async def _ready(self, _request):
        # Share in-flight work, never an outdated successful result.
        # A disconnected or timed-out caller cannot spawn extra blocked threads.
        if self._probe_task is None or self._probe_task.done():
            self._probe_task = asyncio.create_task(self._check_database())
        try:
            database_ok = await asyncio.wait_for(
                asyncio.shield(self._probe_task),
                timeout=self._probe_timeout_seconds,
            )
        except TimeoutError:
            database_ok = False
            if runtime_health.snapshot()["database_ready"]:
                runtime_health.mark_database_unavailable()
                log_event(LOGGER, "database_readiness_timeout", level=40)
        snapshot = runtime_health.snapshot()
        ready = database_ok and snapshot["status"] == "ready"
        return web.json_response(snapshot, status=200 if ready else 503)

    async def _metrics(self, _request):
        return web.Response(
            text=runtime_health.prometheus_metrics(),
            content_type="text/plain",
        )

    async def start(self):
        if not self.enabled or self.runner is not None:
            return False
        host = os.environ.get("UMACLUB_HEALTH_HOST", "127.0.0.1")
        port = _health_port()
        application = web.Application()
        application.add_routes(
            [
                web.get("/health/live", self._live),
                web.get("/health/ready", self._ready),
                web.get("/metrics", self._metrics),
            ]
        )
        self.runner = web.AppRunner(application, access_log=None)
        await self.runner.setup()
        self.site = web.TCPSite(self.runner, host=host, port=port)
        await self.site.start()
        log_event(LOGGER, "health_server_started", host=host, port=port)
        return True

    async def stop(self):
        if self.runner is None:
            return
        await self.runner.cleanup()
        self.runner = None
        self.site = None


health_server = HealthServer()
