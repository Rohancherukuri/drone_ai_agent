"""Command-line entry points: `uv run sentinel-api` and `uv run sentinel-worker`."""

from __future__ import annotations

import asyncio

import uvicorn

from .core.config import get_settings


def api() -> None:
    """Serve the HTTP API. Address, port and proxy trust come from the environment."""
    s = get_settings()
    uvicorn.run("sentinel.main:app", host=s.host, port=s.port, reload=s.reload,
                proxy_headers=bool(s.trusted_proxies), forwarded_allow_ips=s.trusted_proxies or None,
                log_config=None, access_log=False)  # ServiceLogs and the request log replace uvicorn's own


def worker() -> None:
    """Analyse missions from the Redis queue until told to stop."""
    from .worker import main

    asyncio.run(main())
