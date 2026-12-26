"""Follows objects between frames and turns movement into log entries.

Matching happens on the ground plane when telemetry is available, because the drone itself moves and
image positions alone would jump. Without telemetry it falls back to image coordinates.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime

import numpy as np
from scipy.optimize import linear_sum_assignment

from ..core.config import Site
from ..domain.models import Box, Category, Detection, Event, EventKind, FramePacket
from ..kernels.geometry import ZoneIndex, kalman_update, pixel_to_ground, predict_and_distance

MAX_SPEED = {"person": 3.0, "vehicle": 14.0, "item": 0.4, "animal": 6.0, "hazard": 1.0, "unknown": 8.0}
NOISE = {"person": 0.4, "vehicle": 0.8, "item": 0.2, "animal": 0.6, "hazard": 4.0, "unknown": 2.0}
STILL_RADIUS_M = 3.0
CONFIRM_SCORE = 0.6
IMAGE_SPAN_M = 50.0  # nominal width of a view, used to scale image coordinates without telemetry


@dataclass
class Track:
    """One object followed from frame to frame."""

    id: str
    category: Category
    detection: Detection
    first_seen: datetime
    last_seen: datetime
    state: np.ndarray
    cov: np.ndarray
    zone: str | None
    zone_since: datetime
    anchor: np.ndarray
    still_since: datetime
    grounded: bool
    hits: int = 1
    confirmed: bool = False
    entity_id: str | None = None
    activity: str | None = None
    been_inside: bool = False
    frames: list[int] = field(default_factory=list)
    zone_frames: list[int] = field(default_factory=list)
    colors: Counter = field(default_factory=Counter)
    makes: Counter = field(default_factory=Counter)

    @property
    def position(self) -> np.ndarray:
        """Current position in metres."""
        return self.state[:2]

    def dwell(self) -> float:
        """Seconds spent in the current zone."""
        return (self.last_seen - self.zone_since).total_seconds()

    def still(self) -> float:
        """Seconds since it last moved more than a few metres."""
        return (self.last_seen - self.still_since).total_seconds()

    @property
    def name(self) -> str:
        """A name from the colour and make seen most often, so one bad frame cannot rename it."""
        d = self.detection.model_copy(update={
            "color": self.colors.most_common(1)[0][0] if self.colors else None,
            "make_model": self.makes.most_common(1)[0][0] if self.makes else None})
        return d.name


class Tracker:
    """Matches detections to tracks and reports what changed."""

    def __init__(self, mission: str, site: Site, max_gap_s: float = 30) -> None:
        self.mission, self.site, self.max_gap_s = mission, site, max_gap_s
        self.zones = ZoneIndex([z.polygon for z in site.zones])
        self.active: list[Track] = []
        self._last_ts: datetime | None = None
        self._next = 1

    def locate(self, packet: FramePacket, detections: list[Detection]) -> None:
        """Set each detection's ground position and zone from its box and the drone's telemetry."""
        boxed: list[tuple[Detection, Box]] = [(d, d.box) for d in detections if d.box]
        t = packet.telemetry
        if not t or not boxed:
            return
        cam = self.site.camera
        # Overhead views show the object's centre; oblique ones touch the ground at the box's foot.
        points = np.array([[(b.x1 + b.x2) / 2, (b.y1 + b.y2) / 2] if t.pitch_deg < -50 else b.foot for _, b in boxed])
        ground = pixel_to_ground(points, (t.x, t.y, t.alt_m, t.heading_deg, t.pitch_deg), cam.hfov_deg, cam.aspect)
        zones = self.zones.locate(ground)
        for (d, _), xy, zone in zip(boxed, ground, zones, strict=True):
            if np.isfinite(xy).all():
                d.world = (float(xy[0]), float(xy[1]))
                d.zone = self.site.zones[zone].id if zone is not None else None

    def _position(self, d: Detection) -> tuple[np.ndarray, bool]:
        """Best available position, and whether it is on the ground plane."""
        if d.world:
            return np.array(d.world), True
        if d.box:
            return np.array([(d.box.x1 + d.box.x2) / 2, (d.box.y1 + d.box.y2) / 2]) * IMAGE_SPAN_M, False
        # Text with no box: stand in the middle of the zone it names.
        zone = self.site.zone(d.zone)
        return (np.mean(zone.polygon, axis=0) if zone else np.zeros(2)), True

    def _match(self, detections: list[Detection], dt: float) -> dict[int, Track]:
        """Pair detections with tracks at the lowest total cost."""
        if not self.active or not detections:
            return {}
        positions = [self._position(d) for d in detections]
        pred, cov, dist = predict_and_distance(
            np.stack([t.state for t in self.active]), np.stack([t.cov for t in self.active]), dt, np.stack([p for p, _ in positions]))
        # Cost is distance as a share of how far this kind of object could have moved, plus a penalty
        # when looks disagree. 1e6 marks an impossible pair.
        cost = np.full(dist.shape, 1e6)
        for i, track in enumerate(self.active):
            elapsed = max(dt, 0.1)
            for j, d in enumerate(detections):
                if d.category != track.category or positions[j][1] != track.grounded:
                    continue
                # A label with no box only has a zone, so neighbouring zones must stay reachable.
                slack = 40 if d.box is None else 2.5
                gate = MAX_SPEED[d.category] * elapsed + slack
                straight = float(np.linalg.norm(track.position - positions[j][0]))
                if straight > gate:
                    continue
                penalty = 0.5 * (d.color is not None and bool(track.colors) and d.color not in track.colors)
                penalty += 1.0 * (d.make_model is not None and bool(track.makes) and d.make_model not in track.makes)
                penalty += 0.3 * (d.label != track.detection.label)
                if penalty < 1.5:
                    cost[i, j] = min(dist[i, j], straight) / gate + penalty
        # The assignment is optimal over all pairs, so two trucks passing do not swap identities.
        rows, cols = linear_sum_assignment(cost)
        matched = {}
        for i, j in zip(rows, cols, strict=True):
            if cost[i, j] < 1e5:
                self.active[i].state, self.active[i].cov = pred[i], cov[i]
                matched[int(j)] = self.active[i]
        return matched

    def update(self, packet: FramePacket, detections: list[Detection]) -> tuple[list[Track], list[Event]]:
        """Returns the confirmed tracks seen in this frame and what changed about them."""
        now = packet.ts
        dt = (now - self._last_ts).total_seconds() if self._last_ts else 0.0
        self._last_ts = now
        self.active = [t for t in self.active if (now - t.last_seen).total_seconds() <= self.max_gap_s]
        matched = self._match(detections, dt)
        seen: list[Track] = []
        events: list[Event] = []
        for j, d in enumerate(detections):
            position, grounded = self._position(d)
            track = matched.get(j)
            if track is None:
                track = self._start(d, position, grounded, now)
            else:
                self._advance(track, d, position, now)
            if d.color:
                track.colors[d.color] += 1
            if d.make_model:
                track.makes[d.make_model] += 1
            track.frames.append(packet.index)
            d.track_id = track.id
            if not track.confirmed and (track.hits >= 2 or d.confidence >= CONFIRM_SCORE):
                track.confirmed = True
                track.zone = d.zone
                track.activity = d.activity
                events.append(self._event(packet, track, "spotted", f"{track.name} spotted at {self.site.zone_name(d.zone)}"))
            elif track.confirmed:
                events += self._changes(packet, track, d)
            track.zone_frames.append(packet.index)
            here = self.site.zone(d.zone)
            track.been_inside |= here is not None and here.kind in ("interior", "restricted")
            if track.confirmed:
                seen.append(track)
        return seen, events

    def _start(self, d: Detection, position: np.ndarray, grounded: bool, now: datetime) -> Track:
        """Begin following a new object."""
        track = Track(id=f"T{self._next}", category=d.category, detection=d, first_seen=now, last_seen=now,
                      state=np.array([*position, 0, 0], np.float32), cov=np.diag([4, 4, 25, 25]).astype(np.float32),
                      zone=d.zone, zone_since=now, anchor=position, still_since=now, grounded=grounded)
        self._next += 1
        self.active.append(track)
        return track

    def _advance(self, track: Track, d: Detection, position: np.ndarray, now: datetime) -> None:
        """Move a track to its new position."""
        track.state, track.cov = kalman_update(track.state, track.cov, position, NOISE[d.category])
        track.detection, track.last_seen = d, now
        track.hits += 1
        if np.linalg.norm(position - track.anchor) > STILL_RADIUS_M:
            track.anchor, track.still_since = position, now

    def _changes(self, packet: FramePacket, track: Track, d: Detection) -> list[Event]:
        """Log entries for a change of zone or activity."""
        events: list[Event] = []
        if d.zone != track.zone and d.zone is not None:
            before, after = self.site.zone(track.zone), self.site.zone(d.zone)
            outside = ("public", "gate")
            if after is None:
                return events
            if before and before.kind in outside and after.kind not in outside:
                events.append(self._event(packet, track, "entered", f"{track.name} entered the property through {before.name}", d.zone))
            elif track.been_inside and after.kind == "public":
                track.been_inside = False
                events.append(self._event(packet, track, "left", f"{track.name} left the property", d.zone))
            else:
                events.append(self._event(packet, track, "moved", f"{track.name} moved to {after.name}", d.zone))
            track.zone, track.zone_since = d.zone, packet.ts
            track.zone_frames = []
        if d.activity and d.activity != track.activity:
            if d.activity in ("climbing", "lying", "running", "parked"):
                events.append(self._event(packet, track, "activity", f"{track.name} is {d.activity} at {self.site.zone_name(d.zone)}"))
            track.activity = d.activity
        return events

    def _event(self, packet: FramePacket, track: Track, kind: EventKind, text: str, zone: str | None = None) -> Event:
        """Build one log entry."""
        return Event(id=f"{self.mission}_{packet.index}_{track.id}_{kind}", mission=self.mission, ts=packet.ts,
                     frame=packet.index, kind=kind, category=track.category, text=text, zone=zone or track.zone, track_id=track.id)
