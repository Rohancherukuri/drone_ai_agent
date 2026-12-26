"""Builds every long-lived object once. The API and the worker both start here."""

from __future__ import annotations

from dataclasses import dataclass

from ..agents.assistant import Assistant
from ..agents.dashboards import DashboardData, DashboardWriter
from ..agents.llm import Models
from ..agents.review_crew import ReviewCrew
from ..agents.summary import Summariser
from ..core.config import Settings, Site, load_site
from ..core.embeddings import make_embedder
from ..ingestion.simulator import Renderer, Scenario, load_scenarios
from ..kernels.geometry import ZoneIndex, warm_up
from ..perception.mirage import MiragePerception
from ..rules.engine import Rule, load_rules
from ..storage.bus import Bus, make_bus
from ..storage.repository import Repository


@dataclass
class Container:
    """Everything a route or a worker needs."""

    settings: Settings
    site: Site
    rules: list[Rule]
    scenarios: dict[str, Scenario]
    repo: Repository
    bus: Bus
    models: Models
    crew: ReviewCrew
    summariser: Summariser
    assistant: Assistant
    dashboards: DashboardWriter
    data: DashboardData
    mirage: MiragePerception
    renderer: Renderer

    @classmethod
    async def create(cls, settings: Settings, bus: Bus | None = None) -> Container:
        """Load configuration, connect to storage and compile the JAX kernels."""
        site = load_site(settings)
        rules = load_rules(settings.config_dir / "rules.yaml", site)
        settings.media_dir.mkdir(parents=True, exist_ok=True)
        repo = Repository(settings, make_embedder(settings.embedder))
        await repo.connect(attempts=1 if "://" in settings.surreal_url and settings.surreal_url.startswith(("mem", "surrealkv", "file")) else 30)
        bus = bus or make_bus(settings.redis_url)
        models = Models(settings)
        warm_up(ZoneIndex([z.polygon for z in site.zones]))
        return cls(settings=settings, site=site, rules=rules, scenarios=load_scenarios(settings.config_dir / "scenarios"), repo=repo, bus=bus,
                   models=models, crew=ReviewCrew(Models(settings.for_reviews()), site.name, site.tz), summariser=Summariser(models, site),
                   assistant=Assistant(repo, bus, models, site), dashboards=DashboardWriter(models), data=DashboardData(repo, site),
                   mirage=MiragePerception(), renderer=Renderer(site))

    async def close(self) -> None:
        """Close connections."""
        await self.bus.close()
        await self.repo.close()
