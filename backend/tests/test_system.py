"""The whole system through its HTTP API, on a real in-memory SurrealDB."""

import asyncio
import csv
import json
import os
import shutil
import socket
import subprocess
from datetime import datetime

import cv2
import numpy as np
import pytest
from starlette.testclient import TestClient

from conftest import DAY
from fake_models import FakeModels
from sentinel.api.app import create_app
from sentinel.ingestion.simulator import Renderer, ScenarioSource, load_scenarios
from sentinel.services.container import Container
from sentinel.services.runner import MissionRunner

EXPECTED = {("loitering_night", "00:01"), ("fence_climb", "02:30"), ("restricted_area", "02:30"), ("loitering_night", "02:31"),
            ("repeat_vehicle", "15:20"), ("gate_blocked", "15:22"), ("unattended_item", "17:31"), ("person_down", "19:10"),
            ("fire_smoke", "21:45"), ("low_battery", "21:46")}


async def ask(client, mission, question, session="s"):
    r = await client.post(f"/api/missions/{mission}/ask", json={"question": question, "session": session})
    assert r.status_code == 200, r.text
    return r.json()


async def test_a_full_day(client, site):
    m = await client.run("day")
    assert (m["status"], m["error"], m["frames_done"], len(m["segments"])) == ("done", None, 217, 9)
    base = f"/api/missions/{m['id']}"

    alerts = (await client.get(f"{base}/alerts")).json()
    local = lambda a: datetime.fromisoformat(a["ts"]).astimezone(site.tz).strftime("%H:%M")  # noqa: E731
    assert {(a["rule_id"], local(a)) for a in alerts} == EXPECTED and len(alerts) == len(EXPECTED)
    assert all(a["why"] and a["evidence"] and a["recommendation"] and a["review"] for a in alerts)

    # The index, by object, colour, place, time and meaning.
    async def frames(**q):
        r = await client.get(f"{base}/frames", params={"limit": 500, **q})
        assert r.status_code == 200, r.text
        return r.json()

    trucks = await frames(object="truck")
    assert {"pickup truck", "truck"} <= {d["label"] for f in trucks for d in f["detections"]}
    assert all(any(d["zone"] == "garage" for d in f["detections"]) for f in await frames(object="pickup", zone="garage"))
    assert len(await frames(start="2026-12-20T12:00:00", end="2026-12-20T12:01:00")) == 13
    assert "climbing" in (await frames(q="someone climbing over the fence", limit=1))[0]["caption"]
    truck = next(e for e in (await client.get(f"{base}/entities")).json() if e["name"] == "Blue Ford F150")
    assert (truck["entries"], truck["sightings"]) == (2, 4)
    assert [f["index"] for f in await frames(entity=truck["id"])] == truck["frames"]
    assert (await client.get(f"{base}/frames/5/image")).content[:2] == b"\xff\xd8"

    # Questions, including a follow-up that relies on the one before.
    assert "twice, at 08:05 and 15:20" in (await ask(client, m["id"], "How many times did the blue Ford F150 enter today?"))["text"]
    assert "12:45" in (await ask(client, m["id"], "and when did it leave?"))["text"]
    assert "backpack" in (await ask(client, m["id"], "What objects were in the video?"))["text"]
    assert "loitering at main gate, 00:01" in (await ask(client, m["id"], "What happened at midnight?"))["text"]
    assert "lying" in (await ask(client, m["id"], "Did anyone collapse?"))["text"]
    assert "No" in (await ask(client, m["id"], "Is there a dog?"))["text"]

    r = await client.patch(f"{base}/alerts/{alerts[0]['id']}", json={"status": "acknowledged"})
    assert r.json()["status"] == "acknowledged"
    assert (await client.post(f"{base}/data/totals", json={})).json()["open"] == len(EXPECTED) - 1


async def test_a_quiet_morning_raises_nothing(client):
    m = await client.run("quiet")
    assert (await client.get(f"/api/missions/{m['id']}/alerts")).json() == []
    assert "no alerts" in m["summary"]


async def test_positions_come_from_pixels_and_telemetry(site, settings):
    """The zone worked out from box plus drone pose must match where the simulator put the object."""
    scenario = load_scenarios(settings.config_dir / "scenarios")["day"]
    from sentinel.perception.text import TextPerception
    from sentinel.tracking.tracker import Tracker
    reader, tracker, checked, wrong = TextPerception(site), Tracker("t", site), 0, 0
    async for packet in ScenarioSource(scenario, site, DAY):
        found = (await reader.analyse(packet)).detections
        said = [d.zone for d in found]
        tracker.locate(packet, found)
        checked += len(found)
        wrong += sum(a != d.zone for a, d in zip(said, found, strict=True))
    # Zones can differ by a frame where an object stands on a boundary line.
    assert checked > 200 and wrong / checked < 0.02, f"{wrong} of {checked}"


async def test_live_feed(client):
    m = (await client.post("/api/missions/live", json={"name": "Gate"})).json()
    for s in range(0, 70, 10):
        r = await client.post(f"/api/missions/{m['id']}/frames", json={"ts": f"2026-12-20T00:{s // 60:02d}:{s % 60:02d}+05:30", "description": f"Frame {s}: person at gate"})
        assert r.status_code == 202, r.text
    await client.post(f"/api/missions/{m['id']}/finish")
    assert (await client.finish(m["id"]))["status"] == "done"
    alerts = (await client.get(f"/api/missions/{m['id']}/alerts")).json()
    assert [a["text"] for a in alerts] == ["Person loitering at main gate, 00:01."]
    assert (await client.post(f"/api/missions/{m['id']}/frames", json={"ts": "2026-12-20T00:02:00+05:30", "description": "x"})).status_code == 409


@pytest.fixture
def footage(tmp_path, site, settings):
    """The 08:05 patrol rendered to a real video file, with telemetry beside it."""
    scenario = load_scenarios(settings.config_dir / "scenarios")["day"]
    scenario.interval_s = 1
    scenario.patrols = [scenario.patrols[2]]
    path, table = tmp_path / "patrol.mp4", tmp_path / "t.csv"
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 1, (960, 540))
    with table.open("w", newline="") as f:
        rows = csv.writer(f)
        rows.writerow(["t", "x", "y", "alt_m", "heading_deg", "pitch_deg"])
        for p in list(ScenarioSource(scenario, site, DAY, Renderer(site)).frames())[:30]:
            out.write(p.image[:, :, ::-1])
            rows.writerow([p.index - 1, p.telemetry.x, p.telemetry.y, p.telemetry.alt_m, 0, p.telemetry.pitch_deg])
    out.release()
    return path, table


async def upload(client, footage):
    with footage[0].open("rb") as v, footage[1].open("rb") as t:
        r = await client.post("/api/missions/upload", files={"video": ("patrol.mp4", v), "telemetry": ("t.csv", t)}, data={"start": "2026-12-20T08:05:00"})
    assert r.status_code == 201, r.text
    return await client.finish(r.json()["id"])


async def test_video_without_any_model_says_so(make_client, settings, footage):
    settings.perception = "motion"
    client = await make_client(settings)
    m = await upload(client, footage)
    assert (m["status"], m["frames_done"]) == ("done", 30)
    frames = (await client.get(f"/api/missions/{m['id']}/frames")).json()
    assert all("not identified" in f["degraded"] for f in frames)
    # "Nothing was seen" would read as an all-clear.
    assert "could not be identified" in m["summary"] and "Nothing" not in m["summary"]


def test_movement_detection_against_the_truth(site, settings):
    """The simulator knows where everything is, so misses and false alarms can both be counted."""
    from sentinel.perception.motion import MotionPerception
    scenario = load_scenarios(settings.config_dir / "scenarios")["day"]
    scenario.interval_s = 1
    scenario.patrols = [scenario.patrols[2]]
    detector, found, moving, false = MotionPerception(), 0, 0, 0

    def touches(a, b):
        return min(a.x2, b.x2 + 0.03) > max(a.x1, b.x1 - 0.03) and min(a.y2, b.y2 + 0.05) > max(a.y1, b.y1 - 0.05)

    for p in list(ScenarioSource(scenario, site, DAY, Renderer(site)).frames())[:60]:
        detections, _ = detector._detect(p.image)
        false += sum(not any(touches(d.box, b) for b in p.boxes) for d in detections)
        if "driving" in p.description:
            moving += 1
            found += any(touches(d.box, p.boxes[0]) for d in detections)
    assert found / moving > 0.9 and false <= 3, f"found {found} of {moving}, {false} false"


async def test_video_with_a_vision_model(make_client, settings, footage):
    settings.perception = "vlm"
    with FakeModels() as fake:
        settings.llm_base_url = fake.url
        client = await make_client(settings)
        m = await upload(client, footage)
        frame = (await client.get(f"/api/missions/{m['id']}/frames/3")).json()
    assert frame["provider"] == "vlm" and frame["degraded"] is None
    truck = next(d for d in frame["detections"] if d["category"] == "vehicle")
    assert (truck["color"], truck["make_model"]) == ("blue", "Ford F150") and truck["world"] and truck["zone"]
    sent = next(r for r in fake.requests if r.get("response_format"))
    assert sent["response_format"]["type"] == "json_schema"
    assert any(part.get("type") == "image_url" for part in sent["messages"][-1]["content"])


async def test_agents_with_a_language_model(make_client, settings):
    with FakeModels() as fake:
        settings.llm_base_url = fake.url
        client = await make_client(settings)
        m = await client.run("day")
        assert (m["summary"], m["summary_by"]) == (fake.summary, settings.llm_model)
        alerts = (await client.get(f"/api/missions/{m['id']}/alerts")).json()
        assert all(a["review"]["author"].startswith("review crew") for a in alerts)

        a = await ask(client, m["id"], "How often did the truck enter?")
        assert (a["text"], a["by"]) == (fake.answer, settings.llm_model) and a["frames"]
        fake.answer = "It entered 7 times, last at 16:44."
        a = await ask(client, m["id"], "How many times did the blue Ford F150 enter?")
        assert a["by"] == "index" and "twice" in a["text"]  # made-up numbers are thrown away

        r = (await client.post(f"/api/missions/{m['id']}/dashboard", json={"prompt": "table of alerts please"})).json()
        assert r["by"] == settings.llm_model and r["program"] == fake.dashboard


async def test_the_crew_cannot_wave_away_a_critical_alert(make_client, settings):
    with FakeModels() as fake:
        fake.dispatcher |= {"verdict": "likely_benign"}
        settings.llm_base_url = fake.url
        client = await make_client(settings)
        m = await client.run("day")
        alerts = (await client.get(f"/api/missions/{m['id']}/alerts")).json()
    assert {a["review"]["verdict"] for a in alerts if a["severity"] == "critical"} == {"needs_check"}


async def test_an_unreachable_model_does_not_stop_alerts(make_client, settings):
    settings.llm_base_url = "http://127.0.0.1:9/v1"
    client = await make_client(settings)
    m = await client.run("day")
    assert (m["status"], m["summary_by"]) == ("done", "template")
    assert len((await client.get(f"/api/missions/{m['id']}/alerts")).json()) == len(EXPECTED)


async def test_bad_input_is_refused(make_client, settings):
    settings.api_key = "secret"
    settings.model_calls_per_minute = 1
    client = await make_client(settings)
    key = {"X-API-Key": "secret"}
    file = {"video": ("x.mp4", b"not a video")}
    assert (await client.post("/api/missions/upload", files=file)).status_code == 401
    r = await client.post("/api/missions/upload", files=file, headers=key)
    assert r.status_code == 422 and list(settings.media_dir.iterdir()) == []
    assert (await client.post("/api/missions", json={"scenario": "nope"})).status_code == 404
    assert (await client.get("/api/missions/nope")).status_code == 404
    assert (await client.get("/api/missions/..%2f..%2fetc/frames/1/image")).status_code == 404
    m = await client.run("quiet")
    assert (await client.post(f"/api/missions/{m['id']}/data/__class__", json={})).status_code == 404
    codes = [(await client.post(f"/api/missions/{m['id']}/ask", json={"question": "hi"})).status_code for _ in range(2)]
    assert codes[-1] == 429


def test_live_updates_over_websocket(settings):
    with TestClient(create_app(settings)) as c:
        m = c.post("/api/missions", json={"scenario": "day", "day": DAY.isoformat(), "delay_s": 0.02}).json()
        seen = set()
        with c.websocket_connect(f"/api/missions/{m['id']}/live") as ws:
            while not {"frame", "event", "alert", "review", "mission"} <= seen:
                seen.add(json.loads(ws.receive_text())["type"])


@pytest.mark.skipif(not (shutil.which("redis-server") or os.environ.get("TEST_REDIS_URL")), reason="needs Redis")
async def test_redis_queue_live_feed_and_takeover(settings):
    url, server = os.environ.get("TEST_REDIS_URL"), None
    if not url:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        server = subprocess.Popen(["redis-server", "--port", str(port), "--save", ""], stdout=subprocess.DEVNULL)  # noqa: ASYNC220
        url = f"redis://127.0.0.1:{port}"
        await asyncio.sleep(0.5)
    try:
        settings.redis_url = url
        c = await Container.create(settings)
        from sentinel.domain.models import Mission
        m = Mission(id="m1", name="x", source="live", created_at=datetime.now(c.site.tz))
        await c.repo.save_mission(m)

        # A worker takes the job and dies without finishing it.
        from sentinel.storage.bus import GROUP, JOBS, RedisBus
        dead = RedisBus(url)
        await dead.r.delete(JOBS, "sentinel:ingest:m1")  # left over from an earlier run
        await dead.enqueue("m1")
        await dead.r.xgroup_create(JOBS, GROUP, id="0", mkstream=True)
        assert await dead.r.xreadgroup(GROUP, "dead", {JOBS: ">"}, count=1)

        got = []
        async with c.bus.subscribe("m1") as messages:
            for s in (0, 30, 60):
                await c.bus.push_frame("m1", {"ts": f"2026-12-20T00:0{s // 60}:{s % 60:02d}+05:30", "description": "person at gate"})
            await c.bus.push_frame("m1", {"end": True})
            c.bus.CLAIM_AFTER_MS = 100
            await asyncio.sleep(0.2)
            worker = asyncio.create_task(c.bus.work(MissionRunner(c).run))
            async with asyncio.timeout(20):
                async for message in messages:
                    got.append(message["type"])
                    if message["type"] == "mission" and message["data"]["status"] == "done":
                        break
            worker.cancel()
        assert got.count("frame") == 3 and got.count("alert") == 1
        assert not await c.bus.allow("k", 0) and await c.bus.allow("k2", 1)
        await c.bus.put("a", "b", 5)
        assert await c.bus.get("a") == "b"
        await dead.close()
        await c.close()
    finally:
        if server:
            server.terminate()


@pytest.mark.skipif(not shutil.which("redis-server"), reason="needs Redis")
async def test_an_idle_worker_waits_and_outlives_a_redis_restart():
    """An idle worker once crashed after five seconds, because waiting looked like a dead connection."""
    from sentinel.storage.bus import RedisBus
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    start = lambda: subprocess.Popen(["redis-server", "--port", str(port), "--save", ""], stdout=subprocess.DEVNULL)  # noqa: E731
    server, done = start(), []
    await asyncio.sleep(0.5)

    async def handler(mission):
        done.append(mission)

    bus = RedisBus(f"redis://127.0.0.1:{port}")
    worker = asyncio.create_task(bus.work(handler))
    frames = asyncio.create_task(anext(aiter(bus.live_frames("m", 60)), None))
    try:
        async with bus.subscribe("m") as messages:
            update = asyncio.create_task(anext(messages))
            await asyncio.sleep(12)  # longer than two waits, with nothing to do
            assert not (worker.done() or frames.done() or update.done())
            await bus.publish("m", {"type": "x"})
            await bus.push_frame("m", {"n": 1})
            assert (await asyncio.wait_for(update, 5), await asyncio.wait_for(frames, 7)) == ({"type": "x"}, {"n": 1})
        await bus.enqueue("before")
        server.terminate()
        server.wait()
        await asyncio.sleep(1)
        server = start()
        await asyncio.sleep(3)
        await bus.enqueue("after")
        async with asyncio.timeout(10):
            while "after" not in done:  # noqa: ASYNC110
                await asyncio.sleep(0.1)
        assert not worker.done()
    finally:
        worker.cancel()
        server.terminate()
        await bus.close()


def test_images_are_rgb_and_sized(site, settings):
    p = next(ScenarioSource(load_scenarios(settings.config_dir / "scenarios")["day"], site, DAY, Renderer(site)).frames())
    assert p.image.shape == (540, 960, 3) and p.image.dtype == np.uint8
