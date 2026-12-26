"""Analysis worker: `uv run sentinel-worker`. Run as many as you need; each takes one mission at a time."""

from __future__ import annotations

import asyncio
import contextlib
import signal

from .core.config import get_settings
from .logs import ServiceLogs, get_logger
from .logs.writer import host_name
from .services.container import Container
from .services.runner import MissionRunner

log = get_logger(__name__)


async def main() -> None:
    """Connect, then analyse missions until the process is asked to stop."""
    settings = get_settings()
    ServiceLogs("worker", settings.log_dir, settings.log_level, host_name(), settings.secrets()).start()
    if not settings.redis_url or settings.surreal_url.startswith("mem"):
        raise SystemExit("A separate worker needs REDIS_URL and a SurrealDB server. Without them, run the API alone.")
    container = await Container.create(settings)
    task = asyncio.create_task(container.bus.work(MissionRunner(container).run))
    for sig in (signal.SIGTERM, signal.SIGINT):
        # Windows has no such handlers. Ctrl+C still stops the worker there.
        with contextlib.suppress(NotImplementedError):
            asyncio.get_running_loop().add_signal_handler(sig, task.cancel)
    log.info("Worker ready", model=settings.llm_model if settings.llm_base_url else None, perception=settings.perception)
    try:
        await task
    except asyncio.CancelledError:
        log.info("Worker stopping")
    finally:
        await container.close()


if __name__ == "__main__":
    asyncio.run(main())
