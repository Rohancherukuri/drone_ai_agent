"""Runs one mission from first frame to summary."""

from __future__ import annotations

import asyncio
import base64
import logging
import time
from collections.abc import AsyncIterable, AsyncIterator
from datetime import date, datetime
from pathlib import Path

import cv2
import numpy as np

from ..agents.frame_graph import FrameAnalyst
from ..agents.summary import segments
from ..domain.models import Alert, FramePacket, Mission
from ..ingestion.simulator import ScenarioSource
from ..ingestion.video import VideoSource, read_telemetry
from ..logs import bound, get_logger, timed
from ..perception.router import PerceptionRouter
from .container import Container

log = get_logger(__name__)
LIVE_IDLE_S = 300


def decode_image(data: str) -> np.ndarray:
    """Decode a base64 picture to RGB, or raise ValueError."""
    raw = np.frombuffer(base64.b64decode(data.split(",", 1)[-1]), np.uint8)
    img = cv2.imdecode(raw, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("image is not a readable JPEG or PNG")
    return cv2.cvtColor(img, cv2.COLOR_BGR2RGB)


class MissionRunner:
    """Feeds a mission's footage to an analyst and publishes what it finds."""

    def __init__(self, c: Container) -> None:
        self.c = c

    def media(self, mission: str) -> Path:
        """Where a mission's files are kept."""
        return self.c.settings.media_dir / mission

    def _source(self, m: Mission) -> AsyncIterable[FramePacket]:
        """Open the right kind of footage."""
        p, site = m.params, self.c.site
        if m.source == "scenario":
            return ScenarioSource(self.c.scenarios[p["scenario"]], site, date.fromisoformat(p["day"]), self.c.renderer)
        if m.source == "video":
            start = datetime.fromisoformat(p["start"])
            rows = read_telemetry(Path(p["telemetry"]), site, start) if p.get("telemetry") else None
            return VideoSource(Path(p["path"]), start, rows, p.get("fps", 1.0), self.c.settings.max_video_s)
        return self._live(m.id)

    async def _live(self, mission: str) -> AsyncIterator[FramePacket]:
        """Frames from a live feed, until it ends or goes quiet."""
        index = 0
        async for raw in self.c.bus.live_frames(mission, LIVE_IDLE_S):
            index += 1
            image = raw.pop("image", None)
            yield FramePacket(index=index, image=decode_image(image) if image else None, **raw)

    async def run(self, mission_id: str) -> None:
        """Analyse a mission. Every line logged meanwhile carries its id."""
        with bound(mission=mission_id):
            await self._guarded(mission_id)

    async def _guarded(self, mission_id: str) -> None:
        """Never raises: a bad mission must not take the worker down with it."""
        m = await self.c.repo.mission(mission_id)
        if m is None or m.status == "failed":
            return
        try:
            if m.status != "done":
                await self._run(m)
            # The result is already on screen. A slow review model only delays its own comments.
            for alert in await self.c.repo.alerts(m.id):
                if alert.review is None:
                    await self._review(alert)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("Mission failed")
            m.status, m.error = "failed", str(exc) or type(exc).__name__
            await self.c.repo.save_mission(m)
            await self._tell(m)

    async def _tell(self, m: Mission) -> None:
        """Send the mission's state to everyone watching."""
        await self.c.bus.publish(m.id, {"type": "mission", "data": m.model_dump(mode="json")})

    async def _run(self, m: Mission) -> None:
        """Analyse every frame, then summarise."""
        repo, bus, s = self.c.repo, self.c.bus, self.c.settings
        await repo.clear(m.id)  # a retried mission starts from a clean slate
        source = await asyncio.to_thread(self._source, m)
        m.status, m.frames_done, m.error = "running", 0, None
        m.frames_total = getattr(source, "total", None)
        await repo.save_mission(m)
        await self._tell(m)
        self.media(m.id).mkdir(parents=True, exist_ok=True)
        log.info("Mission started", source=m.source, name=m.name, frames=m.frames_total)
        started = time.perf_counter()
        router = PerceptionRouter(s, self.c.site, self.c.models, self.c.mirage)
        analyst = FrameAnalyst(m.id, s, self.c.site, self.c.rules, router, repo)
        delay = m.params.get("delay_s", 0)
        # Reviews start as alerts fire and are cancelled if the footage itself fails.
        reviews: list[asyncio.Task[None]] = []
        try:
            async for packet in source:
                if packet.image is not None:
                    await asyncio.to_thread(self._save_image, m.id, packet)
                with bound(frame=packet.index), timed(log, "Frame analysed", logging.DEBUG) as line:
                    state = await analyst.run(packet)
                    line |= {"by": state["analysis"].provider, "objects": len(state["analysis"].detections)}
                m.frames_done = packet.index
                await bus.publish(m.id, {"type": "frame", "data": state["record"].model_dump(mode="json")})
                for event in state["events"]:
                    await bus.publish(m.id, {"type": "event", "data": event.model_dump(mode="json")})
                for alert in state["alerts"]:
                    # The alert goes out first. The crew's opinion follows when it is ready.
                    await bus.publish(m.id, {"type": "alert", "data": alert.model_dump(mode="json")})
                    log.info("Alert raised", rule=alert.rule_id, severity=alert.severity, frame=alert.frame, text=alert.text)
                    reviews.append(asyncio.create_task(self._review(alert)))
                if packet.index % 10 == 0:
                    m.notes = router.notes
                    await repo.save_mission(m)
                if delay:
                    await asyncio.sleep(delay)
        except BaseException:
            for task in reviews:
                task.cancel()
            raise
        frames, events = await repo.frames(m.id, limit=100_000), await repo.events(m.id, limit=100_000)
        alerts, entities = await repo.alerts(m.id), await repo.entities(m.id)
        m.summary, m.summary_by = await self.c.summariser.summarise(entities, alerts, frames)
        m.segments = segments(frames, events, alerts, self.c.site)
        m.notes, m.status = router.notes, "done"
        await repo.save_mission(m)
        await self._tell(m)
        seconds = time.perf_counter() - started
        log.info("Mission finished", frames=m.frames_done, alerts=len(alerts), objects=len(entities), summary_by=m.summary_by,
                 seconds=round(seconds, 1), ms_per_frame=round(seconds * 1000 / max(m.frames_done, 1)))
        await asyncio.gather(*reviews)

    async def _review(self, alert: Alert) -> None:
        """Have the crew review one alert, then save and send the result."""
        review = await self.c.crew.review(alert, await self.c.repo.events(alert.mission))
        await self.c.repo.save_review(alert.id, review)
        await self.c.bus.publish(alert.mission, {"type": "review", "data": {"id": alert.id, "review": review.model_dump()}})

    def _save_image(self, mission: str, packet: FramePacket) -> None:
        """Save a frame's picture, at most 1280 pixels wide."""
        img = packet.image
        if img is None:
            return
        if img.shape[1] > 1280:
            img = cv2.resize(img, (1280, round(img.shape[0] * 1280 / img.shape[1])), interpolation=cv2.INTER_AREA)
        cv2.imwrite(str(self.media(mission) / f"{packet.index}.jpg"), cv2.cvtColor(img, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 82])
