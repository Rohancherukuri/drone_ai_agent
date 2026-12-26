"""Assembles the web application."""

from __future__ import annotations

import asyncio
import logging
import re
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from ..core.config import Settings, get_settings
from ..logs import ServiceLogs, bound, get_logger
from ..services.container import Container
from ..services.runner import MissionRunner
from .routes import insights, logs, missions, system

log = get_logger(__name__)
# Health checks and the log page poll all day. Their successes are logged at debug level.
ROUTINE = ("/api/health", "/api/logs")


async def resume(c: Container) -> None:
    """The in-process queue dies with the process, so pick up what a restart interrupted."""
    for m in await c.repo.missions(limit=200):
        if m.status not in ("queued", "running"):
            continue
        if m.source == "live":
            m.status, m.error = "failed", "The server restarted during this live feed"
            await c.repo.save_mission(m)
        else:
            await c.bus.enqueue(m.id)
    for mission_id in await c.repo.missions_awaiting_review():
        await c.bus.enqueue(mission_id)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the web application. Tests pass their own settings."""
    settings = settings or get_settings()
    ServiceLogs("api", settings.log_dir, settings.log_level, secrets=settings.secrets()).start()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        c = app.state.container = await Container.create(settings)
        if not settings.redis_url:
            await resume(c)
        # Without Redis there is no separate worker, so this process does the analysis too.
        worker = None if settings.redis_url else asyncio.create_task(c.bus.work(MissionRunner(c).run))
        log.info("API ready", analysis="separate workers" if settings.redis_url else "in this process",
                 model=settings.llm_model if settings.llm_base_url else None, perception=settings.perception)
        yield  # the application serves requests here
        if worker:
            worker.cancel()
        log.info("API stopping")
        await c.close()

    app = FastAPI(title="Drone security analyst", version="0.1.0", lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json")
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"], allow_headers=["*"])
    for module in (system, missions, insights, logs):
        app.include_router(module.router, prefix="/api")

    @app.middleware("http")
    async def log_request(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        # The web server names each request, so one id links its log line to ours.
        name = request.headers.get("X-Request-ID", "")
        name = name if re.fullmatch(r"[A-Za-z0-9-]{8,64}", name) else uuid.uuid4().hex
        started = time.perf_counter()
        with bound(request=name):
            line = {"method": request.method, "path": request.url.path}
            try:
                response = await call_next(request)
            except Exception:
                log.exception("Request failed", **line)
                raise
            level = logging.ERROR if response.status_code >= 500 else logging.WARNING if response.status_code >= 400 else logging.INFO
            if request.url.path.startswith(ROUTINE) or request.url.path.endswith("/image"):
                level = level if level > logging.INFO else logging.DEBUG
            log.log(level, "Request", **line, status=response.status_code, ms=round((time.perf_counter() - started) * 1000))
        response.headers["X-Request-ID"] = name
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        return response

    if settings.static_dir and settings.static_dir.exists():
        root = settings.static_dir.resolve()

        @app.get("/{path:path}", include_in_schema=False)
        async def frontend(path: str) -> FileResponse:
            file = (root / path).resolve()
            return FileResponse(file if file.is_relative_to(root) and file.is_file() else root / "index.html")

    return app
