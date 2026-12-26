"""Checks shared by the routes: is it there, are you allowed, have you asked too often."""

from __future__ import annotations

import secrets
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request
from starlette.requests import HTTPConnection

from ..domain.models import Mission
from ..services.container import Container


def container(connection: HTTPConnection) -> Container:
    """The objects built at start-up, for HTTP and WebSocket routes alike."""
    return connection.app.state.container


C = Annotated[Container, Depends(container)]


async def existing_mission(mission_id: str, c: C) -> Mission:
    """Load the mission named in the path, or answer 404."""
    m = await c.repo.mission(mission_id)
    if m is None:
        raise HTTPException(404, "There is no mission with that id")
    return m


Found = Annotated[Mission, Depends(existing_mission)]


async def write_access(c: C, x_api_key: Annotated[str, Header()] = "") -> None:
    """Require the API key, when one is set."""
    if c.settings.api_key and not secrets.compare_digest(x_api_key.encode(), c.settings.api_key.encode()):
        raise HTTPException(401, "This action needs a valid X-API-Key header")


async def model_budget(request: Request, c: C) -> None:
    """Model calls are the expensive part, so they are limited per client."""
    who = request.client.host if request.client else "unknown"
    if not await c.bus.allow(f"model:{who}", c.settings.model_calls_per_minute):
        raise HTTPException(429, "Too many questions in the last minute. Wait a little and try again.")
