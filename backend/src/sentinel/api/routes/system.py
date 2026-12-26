"""Health, and the property's own configuration."""

from fastapi import APIRouter, Response

from ..deps import C

router = APIRouter(tags=["system"])


@router.get("/health")
async def health() -> dict:
    """The process is up."""
    return {"status": "ok"}


@router.get("/ready")
async def ready(c: C, response: Response) -> dict:
    """What works right now, including which parts are running without a model."""
    database, bus = await c.repo.ping(), await c.bus.ping()
    model = await c.models.available()
    if not (database and bus):
        response.status_code = 503
    return {"database": database, "bus": bus, "language_model": c.settings.llm_model if model else None,
            "language_model_problem": c.models.problem, "embedder": c.repo.embedder.name, "perception": c.settings.perception}


@router.get("/site")
async def site(c: C) -> dict:
    """The property's plan, for drawing the map."""
    return {"name": c.site.name, "timezone": c.site.timezone, "size_m": c.site.size_m, "camera": c.site.camera.model_dump(),
            "zones": [z.model_dump() for z in c.site.zones], "uploads_open": not c.settings.api_key}


@router.get("/rules")
async def rules(c: C) -> list[dict]:
    """The alert rules in force."""
    return [r.model_dump(exclude_none=True) for r in c.rules]


@router.get("/scenarios")
async def scenarios(c: C) -> list[dict]:
    """The simulated scenarios on offer."""
    return [{"id": s.id, "name": s.name, "description": s.description, "frames": s.frame_count} for s in c.scenarios.values()]
