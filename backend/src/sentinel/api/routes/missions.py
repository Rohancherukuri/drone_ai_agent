"""Start missions, feed them, and read back frames, log, alerts and objects."""

from __future__ import annotations

import asyncio
import shutil
import uuid
from datetime import date, datetime
from pathlib import Path
from typing import Annotated, Literal

import cv2
from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import FileResponse
from pydantic import AwareDatetime, BaseModel, Field, model_validator

from ...domain.models import Alert, Entity, Event, FrameRecord, Mission, Telemetry
from ...ingestion.video import read_telemetry
from ...services.runner import decode_image
from ..deps import C, Found, write_access

router = APIRouter(prefix="/missions", tags=["missions"])
Protected = [Depends(write_access)]


def new_id() -> str:
    """A short random mission id."""
    return "m" + uuid.uuid4().hex[:12]


class StartScenario(BaseModel):
    """Which simulated scenario to play, and how fast."""

    scenario: str
    day: date | None = None
    delay_s: float = Field(0.25, ge=0, le=5, description="Pause between frames, so a person can watch")


@router.post("", status_code=201)
async def start_scenario(body: StartScenario, c: C) -> Mission:
    """Play a simulated scenario."""
    scenario = c.scenarios.get(body.scenario)
    if scenario is None:
        raise HTTPException(404, "There is no scenario with that name")
    now = datetime.now(c.site.tz)
    m = Mission(id=new_id(), name=scenario.name, source="scenario", created_at=now, frames_total=scenario.frame_count,
                params={"scenario": scenario.id, "day": (body.day or now.date()).isoformat(), "delay_s": body.delay_s})
    await c.repo.save_mission(m)
    await c.bus.enqueue(m.id)
    return m


class StartLive(BaseModel):
    """A name for the live feed."""

    name: str = Field("Live feed", max_length=80)


@router.post("/live", status_code=201, dependencies=Protected)
async def start_live(body: StartLive, c: C) -> Mission:
    """Open a live mission, then push frames to it."""
    m = Mission(id=new_id(), name=body.name, source="live", created_at=datetime.now(c.site.tz))
    await c.repo.save_mission(m)
    await c.bus.enqueue(m.id)
    return m


class LiveFrame(BaseModel):
    """One frame from a live feed."""

    ts: AwareDatetime
    telemetry: Telemetry | None = None
    description: str | None = Field(None, max_length=2000)
    image: str | None = Field(None, max_length=8_000_000, description="Base64 JPEG or PNG")

    @model_validator(mode="after")
    def has_content(self) -> LiveFrame:
        """Reject a frame with neither words nor pixels."""
        if not self.description and not self.image:
            raise ValueError("a frame needs a description, an image, or both")
        return self


@router.post("/{mission_id}/frames", status_code=202, dependencies=Protected)
async def push_frame(m: Found, body: LiveFrame, c: C) -> dict:
    """Queue one live frame for analysis."""
    if m.source != "live" or m.status in ("done", "failed"):
        raise HTTPException(409, "This mission is not accepting frames")
    if body.image:
        try:
            await asyncio.to_thread(decode_image, body.image)
        except ValueError as exc:
            raise HTTPException(422, "The image is not a readable JPEG or PNG") from exc
    await c.bus.push_frame(m.id, body.model_dump(mode="json"))
    return {"accepted": True}


@router.post("/{mission_id}/finish", status_code=202, dependencies=Protected)
async def finish(m: Found, c: C) -> dict:
    """End a live mission and write its summary."""
    if m.source != "live":
        raise HTTPException(409, "Only live missions are finished by hand")
    await c.bus.push_frame(m.id, {"end": True})
    return {"accepted": True}


async def _store(upload: UploadFile, path: Path, limit_mb: int) -> None:
    """Copy an upload to disk in pieces, stopping at the size limit."""
    size = 0
    with path.open("wb") as out:
        while chunk := await upload.read(1 << 20):
            size += len(chunk)
            if size > limit_mb << 20:
                raise HTTPException(413, f"The file is larger than {limit_mb} MB")
            await asyncio.to_thread(out.write, chunk)


def _opens(path: Path) -> bool:
    """Whether OpenCV can read at least one frame."""
    capture = cv2.VideoCapture(str(path))
    try:
        return capture.isOpened() and capture.read()[0]
    finally:
        capture.release()


@router.post("/upload", status_code=201, dependencies=Protected)
async def upload(c: C, video: Annotated[UploadFile, File()], telemetry: Annotated[UploadFile | None, File()] = None,
                 start: Annotated[datetime | None, Form()] = None, fps: Annotated[float, Form(gt=0, le=10)] = 1.0) -> Mission:
    """Analyse a video file, with an optional telemetry CSV."""
    start = start or datetime.now(c.site.tz)
    start = start if start.tzinfo else start.replace(tzinfo=c.site.tz)
    mission_id = new_id()
    folder = c.settings.media_dir / mission_id
    folder.mkdir(parents=True)
    try:
        path = folder / "source.video"  # our own name, never the uploaded one
        await _store(video, path, c.settings.max_upload_mb)
        if not await asyncio.to_thread(_opens, path):
            raise HTTPException(422, "The file could not be opened as a video")
        params = {"path": str(path), "start": start.isoformat(), "fps": fps}
        if telemetry is not None and telemetry.filename:
            table = folder / "telemetry.csv"
            await _store(telemetry, table, 10)
            try:
                read_telemetry(table, c.site, start)
            except (ValueError, UnicodeDecodeError) as exc:
                raise HTTPException(422, str(exc)) from exc
            params["telemetry"] = str(table)
    except HTTPException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    m = Mission(id=mission_id, name=Path(video.filename or "Uploaded video").name[:80], source="video", created_at=datetime.now(c.site.tz), params=params)
    await c.repo.save_mission(m)
    await c.bus.enqueue(m.id)
    return m


@router.get("")
async def list_missions(c: C) -> list[Mission]:
    """The most recent missions."""
    return await c.repo.missions()


@router.get("/{mission_id}")
async def get_mission(m: Found) -> Mission:
    """One mission's progress and summary."""
    return m


@router.delete("/{mission_id}", status_code=204, dependencies=Protected)
async def delete_mission(m: Found, c: C) -> None:
    """Remove a finished mission and its images."""
    if m.status in ("queued", "running"):
        raise HTTPException(409, "Wait until the mission has finished")
    await c.repo.clear(m.id, drop=True)
    shutil.rmtree(c.settings.media_dir / m.id, ignore_errors=True)


@router.get("/{mission_id}/frames")
async def frames(m: Found, c: C, object: str | None = None, color: str | None = None, zone: str | None = None, start: datetime | None = None,
                 end: datetime | None = None, entity: str | None = None, q: Annotated[str | None, Query(max_length=300)] = None,
                 limit: Annotated[int, Query(ge=1, le=500)] = 60, offset: Annotated[int, Query(ge=0)] = 0) -> list[FrameRecord]:
    """Query the index by time, object, colour, place or free text. Filters combine."""
    aware = lambda d: d.replace(tzinfo=c.site.tz) if d and not d.tzinfo else d  # noqa: E731
    return await c.repo.frames(m.id, label=object, color=color, zone=zone, start=aware(start), end=aware(end), entity=entity, text=q, limit=limit, offset=offset)


@router.get("/{mission_id}/frames/{index}")
async def frame(m: Found, index: int, c: C) -> FrameRecord:
    """One frame's record."""
    record = await c.repo.frame(m.id, index)
    if record is None:
        raise HTTPException(404, "There is no frame with that number")
    return record


@router.get("/{mission_id}/frames/{index}/image")
async def image(mission_id: str, index: int, c: C) -> FileResponse:
    """One frame's picture."""
    path = c.settings.media_dir / mission_id / f"{index}.jpg"
    if not mission_id.isalnum() or not path.is_file():
        raise HTTPException(404, "There is no image for that frame")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


@router.get("/{mission_id}/events")
async def events(m: Found, c: C) -> list[Event]:
    """The activity log, in time order."""
    return await c.repo.events(m.id)


@router.get("/{mission_id}/entities")
async def entities(m: Found, c: C) -> list[Entity]:
    """Every remembered object."""
    return await c.repo.entities(m.id)


@router.get("/{mission_id}/alerts")
async def alerts(m: Found, c: C) -> list[Alert]:
    """Every alert, in time order."""
    return await c.repo.alerts(m.id)


class AlertChange(BaseModel):
    """The only change a person can make to an alert."""

    status: Literal["acknowledged"]


@router.patch("/{mission_id}/alerts/{alert_id}")
async def change_alert(m: Found, alert_id: str, body: AlertChange, c: C) -> Alert:
    """Mark an alert as acknowledged."""
    alert = await c.repo.alert(alert_id)
    if alert is None or alert.mission != m.id:
        raise HTTPException(404, "There is no alert with that id")
    await c.repo.acknowledge(alert_id)
    alert.status = body.status
    await c.bus.publish(m.id, {"type": "alert", "data": alert.model_dump(mode="json")})
    return alert


@router.websocket("/{mission_id}/live")
async def live(ws: WebSocket, mission_id: str, c: C) -> None:
    """Frames, log entries, alerts and reviews as they happen."""
    await ws.accept()
    async with c.bus.subscribe(mission_id) as messages:
        # Subscribed first, then the current state, so nothing falls between the two.
        if (m := await c.repo.mission(mission_id)) is None:
            await ws.close(4404)
            return
        await ws.send_json({"type": "mission", "data": m.model_dump(mode="json")})

        async def forward() -> None:
            async for message in messages:
                await ws.send_json(message)

        async def watch_for_close() -> None:
            while True:
                await ws.receive_text()

        tasks = [asyncio.create_task(forward()), asyncio.create_task(watch_for_close())]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for t in tasks:
                t.cancel()
            for r in await asyncio.gather(*tasks, return_exceptions=True):
                if isinstance(r, Exception) and not isinstance(r, (WebSocketDisconnect, RuntimeError)):
                    raise r
