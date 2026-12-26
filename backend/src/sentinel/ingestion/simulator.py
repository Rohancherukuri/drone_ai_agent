"""Plays a scenario file as a docked drone's patrols: telemetry, text descriptions and drawn frames.

The analyst never sees actor ids or true positions. It gets what a real feed would give it: the
drone's telemetry, a description of the view, and boxes in image coordinates.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator, Sequence
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Literal

import cv2
import numpy as np
import yaml
from pydantic import BaseModel

from ..core.config import Site
from ..domain.models import Box, FramePacket, Telemetry
from ..kernels.geometry import Pose, ZoneIndex, ground_to_pixel

W, H = 960, 540
PX = 10  # map pixels per metre
SIZES = {"person": (1.3, 1.3), "vehicle": (5.6, 2.4), "item": (0.9, 0.7), "hazard": (7.0, 7.0)}
PAINT = {"blue": (45, 95, 190), "white": (238, 238, 232), "red": (190, 50, 45), "black": (40, 42, 46),
         "silver": (180, 184, 188), "grey": (140, 143, 146), "green": (60, 130, 80)}


Color = tuple[int, int, int]


class Actor(BaseModel):
    """Something that moves through a patrol."""

    kind: Literal["person", "vehicle", "item", "hazard"]
    text: str  # how a camera would describe it, e.g. "blue Ford F150 pickup truck"
    color: str | None = None
    path: list[tuple[float, float, float]]  # seconds, x, y
    activity: list[tuple[float, str]] = []


class Flight(BaseModel):
    """The drone's path and condition during a patrol."""

    path: list[tuple[float, float, float, float]]  # seconds, x, y, altitude
    heading_deg: float = 0
    pitch_deg: float = -72
    battery: tuple[float, float] = (95, 85)
    link: tuple[float, float] = (96, 92)


class Patrol(BaseModel):
    """One flight and whoever is around at the time."""

    name: str
    start: time
    duration_s: int
    flight: Flight
    actors: list[Actor] = []


class Scenario(BaseModel):
    """A day of patrols."""

    id: str
    name: str
    description: str
    interval_s: float = 5
    patrols: list[Patrol]

    @property
    def frame_count(self) -> int:
        """How many frames the scenario will produce."""
        return sum(int(p.duration_s // self.interval_s) + 1 for p in self.patrols)


def load_scenarios(folder: Path) -> dict[str, Scenario]:
    """Read every scenario file in a folder, keyed by id."""
    found = [Scenario.model_validate(yaml.safe_load(f.read_text("utf-8"))) for f in sorted(folder.glob("*.yaml"))]
    return {s.id: s for s in found}


def _along(path: Sequence[tuple[float, ...]], t: float) -> np.ndarray:
    """Interpolate a timed path at second `t`."""
    times = [p[0] for p in path]
    return np.array([np.interp(t, times, [p[i] for p in path]) for i in range(1, len(path[0]))])


def _activity(actor: Actor, t: float) -> str:
    """What an actor is doing at second `t`."""
    current = [a for start, a in actor.activity if start <= t]
    return current[-1] if current else ""


class Renderer:
    """Draws the property once as a map, then warps it into each camera view."""

    def __init__(self, site: Site) -> None:
        self.site = site
        self.map = self._draw_map()
        ys, xs = np.mgrid[0:H, 0:W]
        fall = np.clip(1.25 - np.hypot((xs - W / 2) / (W / 2), (ys - H / 2) / (H / 2)), 0.25, 1)
        self.night = np.repeat((fall * 255).astype(np.uint8)[..., None], 3, 2)

    def _pt(self, x: float, y: float) -> tuple[int, int]:
        """Site metres to map pixels. North is up, so y flips."""
        return round(x * PX), round((self.site.size_m[1] - y) * PX)

    def _draw_map(self) -> np.ndarray:
        """Draw the property from above, once."""
        w, h = (int(v * PX) for v in self.site.size_m)
        rng = np.random.default_rng(7)
        noise = cv2.resize(rng.integers(0, 26, (h // 8, w // 8), np.uint8), (w, h), interpolation=cv2.INTER_CUBIC)
        img: np.ndarray = np.empty((h, w, 3), np.uint8)
        img[:] = (112, 128, 92)
        img = cv2.subtract(img, cv2.merge([noise] * 3))

        def rect(x1: float, y1: float, x2: float, y2: float, color: Color, outline: Color | None = None) -> None:
            cv2.rectangle(img, self._pt(x1, y1), self._pt(x2, y2), color, -1)
            if outline:
                cv2.rectangle(img, self._pt(x1, y1), self._pt(x2, y2), outline, 4)

        asphalt = (98, 101, 104)
        rect(0, 0, 160, 11, asphalt)
        for dash in range(2, 160, 8):
            rect(dash, 5.3, dash + 4, 5.7, (214, 210, 190))
        rect(75, 11, 85, 62, asphalt)
        rect(30, 28, 126, 36, asphalt)
        rect(26, 28, 40, 42, asphalt)
        rect(102, 28, 150, 60, (110, 113, 116))
        for x in range(104, 150, 5):
            for y in (48, 30):
                cv2.line(img, self._pt(x, y), self._pt(x, y + 9), (225, 225, 220), 3)
        rect(18, 50, 48, 66, (126, 84, 66), (88, 56, 44))
        for x in range(20, 48, 3):
            cv2.line(img, self._pt(x, 50.5), self._pt(x, 65.5), (112, 74, 58), 2)
        for x in (21, 30, 39):
            rect(x, 49, x + 6, 50.4, (208, 208, 202))
        rect(62, 70, 104, 90, (150, 158, 166), (104, 110, 116))
        for x in range(65, 104, 4):
            cv2.line(img, self._pt(x, 70.5), self._pt(x, 89.5), (134, 142, 150), 3)
        rect(66, 62, 100, 70, (124, 126, 126))
        rect(118, 70, 150, 90, (156, 150, 132), (196, 160, 60))
        for x in (126, 142):
            cv2.circle(img, self._pt(x, 83), 45, (212, 214, 212), -1, cv2.LINE_AA)
            cv2.circle(img, self._pt(x, 83), 45, (150, 152, 152), 4, cv2.LINE_AA)
        fence = (58, 60, 58)
        for a, b in (((0, 12), (74, 12)), ((86, 12), (160, 12)), ((0, 95), (160, 95)), ((1, 12), (1, 95)), ((159, 12), (159, 95))):
            cv2.line(img, self._pt(*a), self._pt(*b), fence, 4)
        for x in (74, 86):
            rect(x - 1, 11, x + 1, 13.5, (208, 176, 60))
        for _ in range(70):
            tx, ty = rng.uniform(3, 157), rng.uniform(15, 93)
            r, g, b = img[self._pt(tx, ty)[1], self._pt(tx, ty)[0]].astype(int)
            if g > r + 8 and g > b + 8:
                cv2.circle(img, self._pt(tx, ty), int(rng.uniform(9, 22)), (62, 92, 58), -1, cv2.LINE_AA)
        return img

    def _draw_actor(self, img: np.ndarray, actor: Actor, t: float) -> None:
        """Draw one actor onto the map."""
        x, y = _along(actor.path, t)
        cx, cy = self._pt(x, y)
        if actor.kind == "vehicle":
            ahead, behind = _along(actor.path, t + 1), _along(actor.path, t - 1)
            d = ahead - behind if np.linalg.norm(ahead - behind) > 0.2 else np.array([0.0, 1.0])
            angle = float(np.degrees(np.arctan2(-d[1], d[0])))
            color = PAINT.get(actor.color or "", (150, 150, 150))
            length, width = (v * PX for v in SIZES["vehicle"])
            corners = lambda s, w, off=0.0: cv2.boxPoints(((cx + off * np.cos(np.radians(angle)), cy + off * np.sin(np.radians(angle))), (s, w), angle)).astype(np.int32)  # noqa: E731
            cv2.fillPoly(img, [corners(length + 4, width + 6) + 4], (52, 56, 50), cv2.LINE_AA)
            cv2.fillPoly(img, [corners(length, width)], color, cv2.LINE_AA)
            cv2.fillPoly(img, [corners(length * 0.24, width * 0.82, length * 0.12)], (34, 42, 52), cv2.LINE_AA)
            if "pickup" in actor.text:
                cv2.fillPoly(img, [corners(length * 0.36, width * 0.74, -length * 0.26)],
                             tuple(int(c * 0.55) for c in color), cv2.LINE_AA)
        elif actor.kind == "person":
            cloth = (196, 106, 40) if "orange" in actor.text else (44, 46, 58)
            if _activity(actor, t) == "lying":
                cv2.ellipse(img, (cx, cy), (11, 5), 25, 0, 360, cloth, -1, cv2.LINE_AA)
                cv2.circle(img, (cx + 11, cy + 5), 4, (196, 156, 128), -1, cv2.LINE_AA)
            else:
                cv2.ellipse(img, (cx + 3, cy + 4), (8, 6), 0, 0, 360, (60, 64, 56), -1, cv2.LINE_AA)
                cv2.ellipse(img, (cx, cy), (8, 5), 0, 0, 360, cloth, -1, cv2.LINE_AA)
                cv2.circle(img, (cx, cy), 4, (196, 156, 128), -1, cv2.LINE_AA)
        elif actor.kind == "item":
            cv2.rectangle(img, (cx - 5, cy - 4), (cx + 5, cy + 4), (150, 40, 40), -1)
        else:
            rng = np.random.default_rng(int(t))
            for _ in range(12):
                ox, oy = rng.normal(0, 16, 2)
                spot = img.copy()
                cv2.circle(spot, (int(cx + ox), int(cy + oy)), int(rng.uniform(14, 28)), (196, 196, 194), -1, cv2.LINE_AA)
                cv2.addWeighted(spot, 0.35, img, 0.65, 0, dst=img)

    def frame(self, pose: Pose, actors: list[Actor], t: float, dark: bool) -> np.ndarray:
        """What the camera sees from `pose` at second `t`, as an RGB image."""
        canvas = self.map.copy()
        for kind in ("item", "vehicle", "person", "hazard"):
            for actor in actors:
                if actor.kind == kind:
                    self._draw_actor(canvas, actor, t)
        cam = self.site.camera
        x, y = pose[0], pose[1]
        ground = np.array([[x - 6, y - 6], [x + 6, y - 6], [x + 6, y + 6], [x - 6, y + 6]])
        view = ground_to_pixel(ground, pose, cam.hfov_deg, cam.aspect) * (W, H)
        source = np.array([[gx * PX, (self.site.size_m[1] - gy) * PX] for gx, gy in ground], np.float32)
        warp = cv2.getPerspectiveTransform(source, view.astype(np.float32))
        img = cv2.warpPerspective(canvas, warp, (W, H), flags=cv2.INTER_AREA, borderValue=(78, 88, 66))
        if dark:
            img = cv2.multiply(img, self.night, scale=1 / 255)
            img = cv2.LUT(img, np.dstack([np.arange(256) * k for k in (0.55, 0.68, 0.9)]).astype(np.uint8))
        return img


class ScenarioSource:
    """Turns a scenario into the frames an analyst receives."""

    def __init__(self, scenario: Scenario, site: Site, day: date, renderer: Renderer | None = None) -> None:
        self.scenario, self.site, self.day = scenario, site, day
        self.renderer = renderer
        self.zones = ZoneIndex([z.polygon for z in site.zones])
        self.total: int | None = scenario.frame_count

    def frames(self) -> Iterator[FramePacket]:
        """Every frame, patrol by patrol."""
        index = 0
        for patrol in self.scenario.patrols:
            start = datetime.combine(self.day, patrol.start, self.site.tz)
            for step in range(int(patrol.duration_s // self.scenario.interval_s) + 1):
                index += 1
                t = step * self.scenario.interval_s
                yield self._frame(index, patrol, start + timedelta(seconds=t), t)

    def _frame(self, index: int, patrol: Patrol, ts: datetime, t: float) -> FramePacket:
        """Build one frame: telemetry, description, boxes and picture."""
        f, cam = patrol.flight, self.site.camera
        x, y, alt = (float(v) for v in _along(f.path, t))
        pose = (x, y, alt, f.heading_deg, f.pitch_deg)
        share = t / max(patrol.duration_s, 1)
        speed = float(np.linalg.norm(_along(f.path, t + 1)[:2] - _along(f.path, t)[:2]))
        telemetry = Telemetry(ts=ts, x=x, y=y, alt_m=alt, heading_deg=f.heading_deg, pitch_deg=f.pitch_deg,
                              battery_pct=round(float(np.interp(share, (0, 1), f.battery)), 1),
                              link_pct=round(float(np.interp(share, (0, 1), f.link)), 1), speed_mps=round(speed, 1))
        phrases, boxes, visible = [], [], []
        for actor in patrol.actors:
            if not actor.path[0][0] <= t <= actor.path[-1][0]:
                continue
            pos = _along(actor.path, t)
            u, v = ground_to_pixel(pos[None], pose, cam.hfov_deg, cam.aspect)[0]
            visible.append(actor)
            if not (0.01 < u < 0.99 and 0.01 < v < 0.99):
                continue
            half = max(SIZES[actor.kind]) / 2
            corners = pos + np.array([[-half, -half], [half, -half], [half, half], [-half, half]])
            pix = np.clip(ground_to_pixel(corners, pose, cam.hfov_deg, cam.aspect), 0, 1)
            boxes.append(Box(x1=pix[:, 0].min(), y1=pix[:, 1].min(), x2=pix[:, 0].max(), y2=pix[:, 1].max()))
            zone = self.zones.locate(pos[None])[0]
            place = self.site.zones[zone].name if zone is not None else "property edge"
            phrases.append(" ".join(p for p in (actor.text, _activity(actor, t), "at", place) if p))
        zone = self.zones.locate(np.array([[x, y]]))[0]
        text = "; ".join(phrases) or f"No people or vehicles at {self.site.zones[zone].name if zone is not None else 'property edge'}"
        dark = ts.hour >= 19 or ts.hour < 6
        image = self.renderer.frame(pose, visible, t, dark) if self.renderer else None
        return FramePacket(index=index, ts=ts, telemetry=telemetry, description=text, boxes=boxes, image=image)

    async def __aiter__(self) -> AsyncIterator[FramePacket]:
        for packet in self.frames():
            yield packet
