"""Types shared by every layer. Nothing here imports a framework other than pydantic."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Category = Literal["person", "vehicle", "item", "animal", "hazard", "unknown"]
Severity = Literal["low", "medium", "high", "critical"]
EventKind = Literal["spotted", "moved", "entered", "left", "activity"]
SEVERITIES: tuple[Severity, ...] = ("low", "medium", "high", "critical")


class Telemetry(BaseModel):
    """Where the drone was and how it was doing, in the site's local metres."""

    ts: datetime
    drone_id: str = "drone-1"
    x: float
    y: float
    alt_m: float = Field(gt=0)
    heading_deg: float = 0
    pitch_deg: float = -90  # -90 looks straight down
    battery_pct: float = 100
    link_pct: float = 100
    speed_mps: float = 0


class Box(BaseModel):
    """Corners as fractions of the image, origin top left."""

    x1: float
    y1: float
    x2: float
    y2: float

    @property
    def foot(self) -> tuple[float, float]:
        """Bottom centre, where an object meets the ground in a slanted view."""
        return (self.x1 + self.x2) / 2, (self.y1 + self.y2) / 2


class Detection(BaseModel):
    """One object in one frame."""

    category: Category
    label: str
    color: str | None = None
    make_model: str | None = None
    detail: str | None = None
    activity: str | None = None
    confidence: float = 1.0
    box: Box | None = None
    # Filled in as the frame moves through the graph.
    world: tuple[float, float] | None = None
    zone: str | None = None
    track_id: str | None = None
    entity_id: str | None = None

    @property
    def name(self) -> str:
        """A readable name such as "Blue Ford F150"."""
        parts = [self.color, self.make_model or self.label]
        text = " ".join(p for p in parts if p)
        if self.detail and self.category == "person":
            text += f" {self.detail}"
        return text[:1].upper() + text[1:]


class FramePacket(BaseModel):
    """One frame as it arrives: pixels, a text description, or both."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    index: int
    ts: datetime
    telemetry: Telemetry | None = None
    description: str | None = None
    boxes: list[Box] | None = None  # positions for a description, in the order it names things
    image: Any | None = Field(default=None, exclude=True, repr=False)  # HxWx3 uint8 RGB


class FrameAnalysis(BaseModel):
    """What a perception provider saw. `degraded` explains a weaker result."""

    caption: str
    detections: list[Detection] = []
    provider: str
    degraded: str | None = None


class FrameRecord(BaseModel):
    """One row of the frame index."""

    mission: str
    index: int
    ts: datetime
    caption: str
    provider: str
    degraded: str | None = None
    detections: list[Detection]
    telemetry: Telemetry | None = None
    has_image: bool = False
    change: float = 0
    score: float | None = None


class Event(BaseModel):
    """One line of the activity log."""

    id: str
    mission: str
    ts: datetime
    frame: int
    kind: EventKind
    category: Category
    text: str
    zone: str | None = None
    track_id: str
    entity_id: str | None = None


class Review(BaseModel):
    """What the review crew concluded. It annotates an alert and never changes its severity."""

    verdict: Literal["confirmed", "needs_check", "likely_benign"]
    assessment: str
    action: str
    concerns: str = ""
    author: str


class Alert(BaseModel):
    """A rule that fired, with its reason and evidence."""

    id: str
    mission: str
    ts: datetime
    frame: int
    rule_id: str
    title: str
    severity: Severity
    text: str
    recommendation: str
    why: str
    zone: str | None = None
    track_id: str | None = None
    entity_id: str | None = None
    evidence: list[int] = []
    status: Literal["open", "acknowledged"] = "open"
    review: Review | None = None


class Entity(BaseModel):
    """An object remembered across the mission."""

    id: str
    mission: str
    category: Category
    name: str
    color: str | None = None
    make_model: str | None = None
    first_seen: datetime
    last_seen: datetime
    sightings: int = 1  # separate visits, not frames
    entries: int = 0
    entry_times: list[datetime] = []
    zones: list[str] = []
    frames: list[int] = []


class Mission(BaseModel):
    """One run over some footage."""

    id: str
    name: str
    source: Literal["scenario", "video", "live"]
    status: Literal["queued", "running", "done", "failed"] = "queued"
    created_at: datetime
    params: dict[str, Any] = {}
    frames_done: int = 0
    frames_total: int | None = None
    summary: str | None = None
    summary_by: str | None = None
    segments: list[dict[str, Any]] = []
    error: str | None = None
    notes: list[str] = []
