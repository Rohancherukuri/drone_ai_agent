import asyncio
import time
from datetime import date

import httpx
import pytest

from sentinel.api.app import create_app
from sentinel.core.config import Settings, load_site

DAY = date(2026, 12, 20)


@pytest.fixture(scope="session")
def site():
    return load_site(Settings(_env_file=None))


@pytest.fixture
def settings(tmp_path):
    return Settings(_env_file=None, media_dir=tmp_path / "media", log_dir=tmp_path / "logs", model_calls_per_minute=1000)


class Client(httpx.AsyncClient):
    async def finish(self, mission_id: str, wait_s: float = 60) -> dict:
        end = time.monotonic() + wait_s
        while time.monotonic() < end:
            m = (await self.get(f"/api/missions/{mission_id}")).json()
            if m["status"] in ("done", "failed"):
                alerts = (await self.get(f"/api/missions/{mission_id}/alerts")).json()
                if all(a["review"] for a in alerts):  # reviews may finish after the mission
                    return m
            await asyncio.sleep(0.1)
        raise AssertionError("mission did not finish")

    async def run(self, scenario: str = "day") -> dict:
        r = await self.post("/api/missions", json={"scenario": scenario, "day": DAY.isoformat(), "delay_s": 0})
        assert r.status_code == 201, r.text
        return await self.finish(r.json()["id"])


@pytest.fixture
async def make_client():
    """Starts the real app, with SurrealDB running in memory, for any settings."""
    open_apps = []

    async def make(settings: Settings) -> Client:
        app = create_app(settings)
        life = app.router.lifespan_context(app)
        await life.__aenter__()
        client = Client(transport=httpx.ASGITransport(app=app), base_url="http://test", timeout=60)
        client.app = app
        open_apps.append((client, life))
        return client

    yield make
    for client, life in open_apps:
        await client.aclose()
        await life.__aexit__(None, None, None)


@pytest.fixture
async def client(make_client, settings):
    return await make_client(settings)
