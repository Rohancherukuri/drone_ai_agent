"""`uv run sentinel-check`: is everything this machine needs installed, downloaded and answering?

It downloads the small models if they are missing, asks each model about a simulated frame of a blue
pickup at the gate, and says how to fix whatever does not work.
"""

from __future__ import annotations

import asyncio
import sys
import time
from collections.abc import Awaitable, Callable
from datetime import date

import httpx

from .agents.llm import Models
from .core.config import Settings, get_settings, load_site
from .core.embeddings import make_embedder
from .domain.models import FrameAnalysis, FramePacket
from .ingestion.simulator import Renderer, ScenarioSource, load_scenarios
from .logs import ServiceLogs
from .logs.writer import describe
from .perception.mirage import MiragePerception
from .perception.vlm import VlmPerception
from .storage.bus import make_bus
from .storage.repository import Repository


class Skip(Exception):  # noqa: N818 - it is an outcome, not an error
    """This part is switched off in the settings."""


class Checks:
    """One method for each thing to check. Each returns what it found, or raises."""

    def __init__(self, settings: Settings) -> None:
        self.s, self.site = settings, load_site(settings)
        self.models = Models(settings)

    def frame(self) -> FramePacket:
        """A drawn frame with a blue pickup at the gate, in daylight."""
        scenario = load_scenarios(self.s.config_dir / "scenarios")["day"]
        source = ScenarioSource(scenario, self.site, date(2026, 1, 1), Renderer(self.site))
        return next(f for f in source.frames() if f.description == "blue Ford F150 pickup truck driving at main gate")

    async def logs(self) -> str:
        """The log folder can be written."""
        self.s.log_dir.mkdir(parents=True, exist_ok=True)
        probe = self.s.log_dir / ".probe"
        probe.write_text("")
        probe.unlink()
        return str(self.s.log_dir)

    async def database(self) -> str:
        """SurrealDB answers and accepts the schema."""
        repo = Repository(self.s, make_embedder("hash"))
        await repo.connect()
        await repo.close()
        return self.s.surreal_url

    async def queue(self) -> str:
        """Redis answers, when it is used."""
        if not self.s.redis_url:
            raise Skip("REDIS_URL is empty, so the API does the analysis itself")
        bus = make_bus(self.s.redis_url)
        ok = await bus.ping()
        await bus.close()
        if not ok:
            raise ConnectionError(f"no answer from {self.s.redis_url}")
        return self.s.redis_url

    async def search_model(self) -> str:
        """The sentence model is downloaded and gives sensible distances."""
        if self.s.embedder == "hash":
            raise Skip("EMBEDDER=hash needs no model")
        embedder = await asyncio.to_thread(make_embedder, self.s.embedder)
        a, b, c = await embedder.embed(["someone climbing over a fence", "an intruder scaling the wall", "a parked car"])
        near, far = (sum(x * y for x, y in zip(a, v, strict=True)) for v in (b, c))
        if near <= far:
            raise ValueError("related sentences came out further apart than unrelated ones")
        return embedder.name

    async def mirage(self) -> str:
        """Mirage is downloaded and can describe a frame."""
        if self.s.perception in ("vlm", "motion"):
            raise Skip(f"PERCEPTION={self.s.perception} does not start with Mirage")
        return seen(await MiragePerception().analyse(await asyncio.to_thread(self.frame)))

    async def language_model(self) -> str:
        """The model server is up, has the model, and it replies."""
        if not self.models.configured:
            raise Skip("LLM_BASE_URL is empty, so templates and the index are used")
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.get(f"{self.s.llm_base_url.rstrip('/')}/models", headers={"Authorization": f"Bearer {self.s.llm_api_key}"})
            r.raise_for_status()
        listed = {m["id"] for m in r.json().get("data") or []}
        missing = {self.s.llm_model, self.s.vlm_model} - listed
        if missing and listed and "11434" in self.s.llm_base_url:
            raise LookupError(f"not downloaded: {', '.join(missing)}")
        reply = await self.models.chat().ainvoke("Reply with the single word: ready")
        return f"{self.s.llm_model} replied: {reply.text.strip()[:40]!r}"

    async def vision_model(self) -> str:
        """The larger model can look at a picture and answer in our format."""
        if not self.models.configured or self.s.perception in ("mirage", "motion"):
            raise Skip("the larger vision model is not in use")
        return seen(await VlmPerception(self.models, self.site).analyse(await asyncio.to_thread(self.frame)))

    async def review_model(self) -> str:
        """The separate review server answers, when there is one."""
        if not self.s.review_base_url:
            raise Skip("REVIEW_BASE_URL is empty, so reviews use the main model")
        models = Models(self.s.for_reviews())
        if not await models.available():
            raise ConnectionError(models.problem)
        return f"{self.s.review_base_url} is up (its replies are too slow to test here)"


def seen(a: FrameAnalysis) -> str:
    """What a model made of the test frame, for a person to judge."""
    names = ", ".join(d.name for d in a.detections) or "nothing"
    return f"shown a blue pickup at a gate, it saw: {names}"


STEPS: list[tuple[str, str, str]] = [
    ("Log folder", "logs", "Set LOG_DIR to a folder you can write to."),
    ("Database", "database", "Start SurrealDB, or check SURREAL_URL and SURREAL_PASS."),
    ("Queue", "queue", "Start Redis, or leave REDIS_URL empty to run without it."),
    ("Search model", "search_model", "Needs internet once, and `uv sync --extra embeddings`. Or set EMBEDDER=hash."),
    ("Mirage", "mirage", "Needs internet once, and `uv sync --extra vision`. On Windows, Smart App Control may block it."),
    ("Language model", "language_model", "Start Ollama, then `ollama pull` the names in LLM_MODEL and VLM_MODEL."),
    ("Vision model", "vision_model", "Use a model that accepts images, and give Ollama OLLAMA_CONTEXT_LENGTH=16384."),
    ("Review model", "review_model", "Start the server at REVIEW_BASE_URL, or leave it empty."),
]


async def run(settings: Settings) -> bool:
    """Run every check in turn and print the results. True if nothing failed."""
    checks, ok = Checks(settings), True
    for title, name, fix in STEPS:
        print(f"{title:<15}", end=" ", flush=True)
        started = time.perf_counter()
        step: Callable[[], Awaitable[str]] = getattr(checks, name)
        try:
            print(f"OK       {await step()} ({time.perf_counter() - started:.1f} s)")
        except Skip as why:
            print(f"skipped  {why}")
        except Exception as exc:
            ok = False
            print(f"FAILED   {describe(exc)}\n{'':<25}{fix}")
    return ok


def main() -> None:
    """Check this machine. The exit code is 1 if anything failed."""
    settings = get_settings()
    ServiceLogs("check", None, "ERROR", secrets=settings.secrets()).start()
    sys.exit(0 if asyncio.run(run(settings)) else 1)
