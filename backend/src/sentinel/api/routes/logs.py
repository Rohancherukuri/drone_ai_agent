"""Reading the logs of every service, and receiving the browser's errors."""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from ...logs import get_logger
from ...logs.reader import Entry, LogReader
from ..deps import C, write_access

router = APIRouter(prefix="/logs", tags=["logs"])
browser = get_logger("browser")


class LogPage(BaseModel):
    """Matching lines, and which services have logs at all."""

    services: list[str]
    entries: list[Entry]


# Logs say more about the system than the footage does, so they need the key when one is set.
@router.get("", dependencies=[Depends(write_access)])
async def read_logs(c: C, service: Annotated[list[str], Query()] = [], level: Literal["debug", "info", "warning", "error", "critical"] = "info",  # noqa: B006
                    q: Annotated[str, Query(max_length=200)] = "", mission: str = "", request: str = "", since: datetime | None = None,
                    limit: Annotated[int, Query(ge=1, le=1000)] = 300) -> LogPage:
    """The newest lines from every service, oldest first."""
    reader = LogReader(c.settings.log_dir, c.settings.extra_logs())
    since = since.replace(tzinfo=c.site.tz) if since and not since.tzinfo else since
    entries = await asyncio.to_thread(reader.read, services=service, level=level, text=q, since=since, limit=limit, mission=mission, request=request)
    return LogPage(services=sorted({*reader.services(), *(e.service for e in entries)}), entries=entries)


class BrowserError(BaseModel):
    """An error the interface caught."""

    message: str = Field(max_length=500)
    stack: str = Field("", max_length=4000)
    page: str = Field("", max_length=100)


@router.post("/browser", status_code=204)
async def browser_error(body: BrowserError, request: Request, c: C) -> None:
    """Record an error from someone's browser next to the server's own lines."""
    who = request.client.host if request.client else "unknown"
    if not await c.bus.allow(f"browser-error:{who}", 20):
        raise HTTPException(429, "Too many error reports")
    browser.error(body.message, service="browser", page=body.page, stack=body.stack)
