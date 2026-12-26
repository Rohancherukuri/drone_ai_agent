"""Questions and dashboards over a mission's results."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, HTTPException
from pydantic import BaseModel, Field

from ...agents.questions import Answer
from ..deps import C, Found, model_budget

router = APIRouter(prefix="/missions/{mission_id}", tags=["insights"])


class Ask(BaseModel):
    """A question, and the browser session it belongs to."""

    question: str = Field(min_length=1, max_length=500)
    session: str = Field("default", max_length=64, pattern=r"^[\w-]+$")


@router.post("/ask", dependencies=[Depends(model_budget)])
async def ask(m: Found, body: Ask, c: C) -> Answer:
    """Answer a question about the footage."""
    return await c.assistant.ask(m.id, body.question, body.session)


class DashboardRequest(BaseModel):
    """What the dashboard should show, in plain words."""

    prompt: str = Field("overview", min_length=1, max_length=500)


@router.post("/dashboard", dependencies=[Depends(model_budget)])
async def dashboard(m: Found, body: DashboardRequest, c: C) -> dict:
    """Write a dashboard layout in OpenUI Lang."""
    program, author = await c.dashboards.write(body.prompt)
    return {"program": program, "by": author}


@router.post("/data/{tool}")
async def data(m: Found, tool: str, c: C, args: Annotated[dict[str, Any] | None, Body()] = None) -> dict:
    """The read-only queries a dashboard can make."""
    if tool not in c.data.tools:
        raise HTTPException(404, "There is no data tool with that name")
    known = {k: str(v) for k, v in (args or {}).items() if k in ("type", "severity") and v}
    return await c.data.tools[tool](m.id, **known)
