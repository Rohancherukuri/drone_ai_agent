"""Chooses which model looks at a frame.

Text goes to the text reader. Pixels get a quick look on every frame; the slower model is called
only when the scene changes, something appears, or a set time has passed.
"""

from __future__ import annotations

from datetime import datetime

from ..agents.llm import Models
from ..core.config import Settings, Site
from ..domain.models import Detection, FrameAnalysis, FramePacket
from ..logs import get_logger
from .base import Perception, PerceptionError
from .mirage import MiragePerception
from .motion import MotionPerception
from .text import TextPerception
from .vlm import VlmPerception

log = get_logger(__name__)


class PerceptionRouter:
    """One per mission: it remembers the previous frame."""

    def __init__(self, settings: Settings, site: Site, models: Models, mirage: MiragePerception | None = None) -> None:
        self.settings = settings
        self.text = TextPerception(site)
        self.motion = MotionPerception()
        self.mirage = mirage or MiragePerception()
        self.vlm = VlmPerception(models, site)
        self.notes: list[str] = []
        self._failures: dict[str, int] = {}
        self._last_deep: datetime | None = None
        self._last_seen: set[tuple[str, str | None]] = set()

    def _order(self) -> list[Perception]:
        """Providers to try, best first, for the chosen mode."""
        mode = self.settings.perception
        if mode == "vlm":
            return [self.vlm, self.mirage, self.motion]
        if mode == "motion":
            return [self.motion]
        return [self.mirage, self.vlm, self.motion]

    async def quick(self, packet: FramePacket) -> FrameAnalysis:
        """Analyse a frame with the first provider that works."""
        if packet.description:
            return await self.text.analyse(packet)
        problem = None
        for provider in self._order():
            # Three failures in a row and a provider sits out the rest of the mission.
            if self._failures.get(provider.name, 0) >= 3:
                continue
            try:
                result = await provider.analyse(packet)
                self._failures[provider.name] = 0
                if provider is self.vlm:
                    self._mark_deep(packet)
                return result
            except PerceptionError as exc:
                self._failures[provider.name] = self._failures.get(provider.name, 0) + 1
                problem = str(exc)
                out = self._failures[provider.name] >= 3
                log.warning("Model stood down for this mission" if out else "Model could not read the frame", model=provider.name, error=problem)
                if problem not in self.notes:
                    self.notes.append(problem)
        raise PerceptionError(problem or "no perception provider is left")

    def needs_careful_look(self, packet: FramePacket, analysis: FrameAnalysis, change: float) -> bool:
        """Whether the larger model should also see this frame."""
        if self.settings.perception not in ("auto", "cascade") or analysis.provider != "mirage":
            return False
        if self._failures.get("vlm", 0) >= 3:
            return False
        seen: set[tuple[str, str | None]] = {(d.category, d.color) for d in analysis.detections if d.category != "unknown"}
        new, self._last_seen = seen - self._last_seen, seen
        due = self._last_deep is None or (packet.ts - self._last_deep).total_seconds() >= self.settings.vlm_interval_s
        return bool(new) or change > self.settings.change_threshold or due

    async def careful(self, packet: FramePacket, quick: FrameAnalysis) -> FrameAnalysis:
        """Add the larger model's reading, or keep the quick one if it fails."""
        try:
            deep = await self.vlm.analyse(packet)
        except PerceptionError as exc:
            self._failures["vlm"] = self._failures.get("vlm", 0) + 1
            log.warning("Careful look failed, keeping the quick one", error=str(exc))
            if str(exc) not in self.notes:
                self.notes.append(str(exc))
            return quick
        self._failures["vlm"] = 0
        self._mark_deep(packet)
        return merge(quick, deep)

    def _mark_deep(self, packet: FramePacket) -> None:
        """Remember when the larger model last looked."""
        self._last_deep = packet.ts


def _iou(a: Detection, b: Detection) -> float:
    """Overlap of two boxes, from 0 to 1."""
    if not a.box or not b.box:
        return 0
    w = min(a.box.x2, b.box.x2) - max(a.box.x1, b.box.x1)
    h = min(a.box.y2, b.box.y2) - max(a.box.y1, b.box.y1)
    if w <= 0 or h <= 0:
        return 0
    area = lambda d: (d.box.x2 - d.box.x1) * (d.box.y2 - d.box.y1)  # noqa: E731
    return w * h / (area(a) + area(b) - w * h)


def merge(quick: FrameAnalysis, deep: FrameAnalysis) -> FrameAnalysis:
    """Take the careful reading, plus people and hazards that only the quick look found."""
    kept = [q for q in quick.detections if q.category in ("person", "hazard")
            and all(_iou(q, d) < 0.3 for d in deep.detections)]
    return FrameAnalysis(caption=deep.caption, detections=[*deep.detections, *kept], provider="mirage+vlm")
