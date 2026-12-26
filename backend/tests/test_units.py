"""The parts in isolation: geometry, reading text, tracking, memory, rules."""

import asyncio
import os
import subprocess
import sys
from datetime import datetime, timedelta

import numpy as np
import pytest

from fake_models import FakeModels
from sentinel.agents.llm import Models, invented_numbers
from sentinel.agents.questions import parse
from sentinel.agents.review_crew import Verdict
from sentinel.core.config import Settings
from sentinel.domain.models import FramePacket, Telemetry
from sentinel.kernels.geometry import ZoneIndex, change_score, ground_to_pixel, pixel_to_ground
from sentinel.perception.mirage import convert as from_mirage
from sentinel.perception.text import TextPerception
from sentinel.perception.vocabulary import read_phrase
from sentinel.rules.engine import RuleEngine, load_rules
from sentinel.tracking.memory import Memory
from sentinel.tracking.tracker import Tracker


class Bench:
    """Feeds text frames through reading, tracking, memory and rules, with no database or graph."""

    def __init__(self, site):
        self.site, self.reader = site, TextPerception(site)
        self.tracker, self.memory = Tracker("t", site), Memory("t", site)
        self.rules = RuleEngine("t", site, load_rules(Settings(_env_file=None).config_dir / "rules.yaml", site))
        self.index, self.events, self.alerts = 0, [], []

    async def see(self, clock: str, text: str, **telemetry):
        self.index += 1
        ts = datetime.fromisoformat(f"2026-12-20T{clock}").replace(tzinfo=self.site.tz)
        t = Telemetry(ts=ts, x=80, y=20, alt_m=25, **telemetry) if telemetry else None
        packet = FramePacket(index=self.index, ts=ts, description=text, telemetry=t)
        found = (await self.reader.analyse(packet)).detections
        tracks, events = self.tracker.update(packet, found)
        self.memory.update(tracks, events, self.index)
        self.events += events
        new = self.rules.evaluate(packet, tracks, self.memory)
        self.alerts += new
        return [a.rule_id for a in new]

    async def hold(self, start: str, text: str, seconds: int, step: int = 10):
        at, fired = datetime.fromisoformat(f"2026-12-20T{start}"), []
        for s in range(0, seconds + 1, step):
            fired += await self.see((at + timedelta(seconds=s)).strftime("%H:%M:%S"), text)
        return fired


@pytest.fixture
def bench(site):
    return Bench(site)


# Geometry

@pytest.mark.parametrize("pose", [(80, 20, 25, 0, -90), (40, 50, 30, 135, -72), (10, 10, 18, 300, -45)])
def test_ground_and_pixel_are_inverses(pose):
    uv = np.random.default_rng(0).uniform(0.05, 0.95, (40, 2))
    ground = pixel_to_ground(uv, pose, 84, 16 / 9)
    assert np.allclose(ground_to_pixel(ground, pose, 84, 16 / 9), uv, atol=1e-3)


def test_straight_down_centre_is_under_the_drone():
    assert np.allclose(pixel_to_ground(np.array([[0.5, 0.5]]), (12, 34, 20, 77, -90), 84, 16 / 9), [[12, 34]], atol=1e-3)


def test_a_ray_above_the_horizon_has_no_ground_point():
    assert np.isnan(pixel_to_ground(np.array([[0.5, 0.0]]), (0, 0, 20, 0, 0), 84, 16 / 9)).all()


def test_time_zones_work_without_the_systems_own_database():
    """Windows has none, so the project must bring its own. Run apart, because zones are cached."""
    code = "from sentinel.core.config import Settings, load_site; print(load_site(Settings(_env_file=None)).tz)"
    run = subprocess.run([sys.executable, "-c", code], env={**os.environ, "PYTHONTZPATH": ""}, capture_output=True, text=True)
    assert run.stdout.strip() == "Asia/Kolkata", run.stderr[-400:]


def test_zones(site):
    index = ZoneIndex([z.polygon for z in site.zones])
    found = [site.zones[i].id if i is not None else None for i in index.locate(np.array([[80, 18], [130, 80], [30, 50], [80, 40], [-5, 5]]))]
    assert found == ["main_gate", "fuel_store", "garage", "yard", None]


def test_change_score_ignores_brightness_but_not_content():
    a = np.random.default_rng(1).integers(0, 200, (36, 64)).astype(np.uint8)
    assert change_score(a, a + 40) < 0.01 < 0.3 < change_score(a, np.random.default_rng(2).integers(0, 200, (36, 64)))


# Reading descriptions

def test_reads_the_assignment_example():
    d = read_phrase("blue truck at gate")
    assert (d.category, d.label, d.color) == ("vehicle", "truck", "blue")


def test_reads_make_and_keeps_clothing_colour_off_the_person():
    assert read_phrase("Blue Ford F-150 parked at garage").make_model == "Ford F150"
    p = read_phrase("person in dark blue jacket standing at main gate")
    assert (p.category, p.color, p.detail, p.activity) == ("person", None, "in dark blue jacket", "standing")


def test_empty_scene_has_no_objects():
    assert read_phrase("No people or vehicles at yard") is None


def test_mirage_record_is_converted():
    a = from_mirage({"scene": {"place": "road by a gate"}, "events": [{"actor": 1, "action": "climbing"}], "text": [{"string": "STOP"}], "objects": [
        {"id": 1, "name": "man", "bbox": [100, 200, 150, 300], "score": 0.8, "description": {"clothing": "black coat"}},
        {"id": 2, "name": "pickup truck", "bbox": [500, 500, 700, 600], "score": 0.9, "description": {"color": "blue"}},
        {"id": 3, "name": "water tower", "bbox": [0, 0, 100, 100]}]})
    man, truck, tower = a.detections
    assert (man.category, man.activity, man.box.x2) == ("person", "climbing", 0.15)
    assert (truck.category, truck.color) == ("vehicle", "blue")
    assert tower.category == "unknown" and "STOP" in a.caption


# Alerts and their limits

async def test_loitering_alert_at_midnight(bench):
    fired = await bench.hold("00:00:00", "person standing at main gate", 60)
    assert fired == ["loitering_night"]
    assert bench.alerts[0].text == "Person loitering at main gate, 00:01."


async def test_no_loitering_before_the_limit_or_by_day(site):
    assert await Bench(site).hold("00:00:00", "person standing at main gate", 50) == []
    assert await Bench(site).hold("11:00:00", "person standing at main gate", 60) == []


async def test_loitering_fires_once_per_person(bench):
    assert await bench.hold("00:00:00", "person standing at main gate", 300) == ["loitering_night"]


async def test_night_window_crosses_midnight(site):
    assert "loitering_night" in await Bench(site).hold("23:59:30", "person standing at main gate", 0) + await _over_midnight(site)


async def _over_midnight(site):
    b, fired = Bench(site), []
    start = datetime(2026, 12, 20, 23, 59, 20, tzinfo=site.tz)
    for s in range(0, 61, 10):
        ts = start + timedelta(seconds=s)
        packet = FramePacket(index=s + 1, ts=ts, description="person standing at main gate")
        tracks, events = b.tracker.update(packet, (await b.reader.analyse(packet)).detections)
        b.memory.update(tracks, events, packet.index)
        fired += [a.rule_id for a in b.rules.evaluate(packet, tracks, b.memory)]
    return fired


async def test_truck_is_logged_with_place_and_time(bench):
    await bench.see("12:00:00", "Blue Ford F150 parked at garage")
    assert bench.events[0].text == "Blue Ford F150 spotted at garage"
    assert bench.events[0].ts.strftime("%H:%M") == "12:00"


async def test_second_entry_is_recognised(bench):
    fired = []
    for hour in ("08", "15"):
        for second, place in (("00", "main gate"), ("05", "yard"), ("10", "garage")):
            fired += await bench.see(f"{hour}:00:{second}", f"blue Ford F150 driving at {place}")
    truck = next(iter(bench.memory.entities.values()))
    assert (truck.entries, truck.sightings, fired) == (2, 2, ["repeat_vehicle"])


async def test_different_trucks_are_kept_apart(bench):
    for second, place in (("00", "main gate"), ("05", "yard")):
        await bench.see(f"08:00:{second}", f"blue Ford F150 driving at {place}; red Tata Ace driving at {place}")
    assert sorted(e.name for e in bench.memory.entities.values()) == ["Blue Ford F150", "Red Tata Ace"]


async def test_people_are_never_linked_between_visits(bench):
    await bench.see("08:00:00", "person in red jacket at yard")
    await bench.see("09:00:00", "person in red jacket at yard")
    assert len(bench.memory.entities) == 2


@pytest.mark.parametrize(("clock", "text", "rule"), [
    ("14:00:00", "person lying at parking lot", "person_down"), ("14:00:00", "person climbing at north fence", "fence_climb"),
    ("14:00:00", "smoke at warehouse", "fire_smoke"), ("14:00:00", "person walking at fuel store", "restricted_area"),
    ("23:00:00", "white van driving at yard", "vehicle_after_hours"),
    ("14:00:00", "; ".join(["person standing at yard"] * 5), "crowd")])
async def test_immediate_alerts(bench, clock, text, rule):
    assert rule in await bench.see(clock, text)


async def test_unattended_item_needs_nobody_near(site):
    assert await Bench(site).hold("14:00:00", "red backpack at warehouse", 60) == ["unattended_item"]
    assert await Bench(site).hold("14:00:00", "red backpack at warehouse; person standing at warehouse", 60) == []


async def test_low_battery_fires_once_and_rearms(bench):
    levels = [26, 24, 20, 60, 22]
    fired = [await bench.see(f"14:00:{i:02d}", "nothing", battery_pct=b) for i, b in enumerate(levels)]
    assert fired == [[], ["low_battery"], [], [], ["low_battery"]]


# Understanding questions

def test_question_parsing(site):
    q = parse("How many times did the blue F150 enter after 2pm?".replace("F150", "Ford F150"), site)
    assert (q.intent, q.color, q.make, q.kind, q.start.hour) == ("count", "blue", "Ford F150", "entered", 14)
    follow = parse("and at the garage?", site, q)
    assert (follow.make, follow.zone, follow.intent) == ("Ford F150", "garage", "count")


def test_number_check():
    facts = ["Blue truck entered at 08:05 and 15:20, 2 entries"]
    assert invented_numbers("It entered twice, at 08:05 and 15:20.", facts) == set()
    assert invented_numbers("It entered three times, last at 16:40.", facts) == {"3", "16", "40"}


async def test_model_check_is_right_the_first_time_for_everyone(monkeypatch):
    """It used to say no to a second caller, and to everyone on a machine that had just started."""
    monkeypatch.setattr("sentinel.agents.llm.time.monotonic", lambda: 5.0)
    with FakeModels() as fake:
        models = Models(Settings(_env_file=None, llm_base_url=fake.url))
        assert await asyncio.gather(*(models.available() for _ in range(3))) == [True, True, True]


def test_review_survives_the_shapes_small_models_answer_in():
    """qwen3.5:4b answers "concerns": [] every time, and each review used to be thrown away for it."""
    base = {"verdict": "Needs check", "assessment": "Someone waited.", "action": "Send the guard."}
    assert Verdict.model_validate({**base, "concerns": []}).concerns == ""
    assert Verdict.model_validate({**base, "concerns": None}).concerns == ""
    v = Verdict.model_validate({**base, "concerns": ["Who it was.", "Where they went."]})
    assert (v.verdict, v.concerns) == ("needs_check", "Who it was. Where they went.")
    with pytest.raises(ValueError):
        Verdict.model_validate({**base, "assessment": {"text": "x"}})
