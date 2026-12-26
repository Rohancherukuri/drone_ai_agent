"""Reads frames that arrive as text, such as 'Frame 1: blue truck at gate'."""

from __future__ import annotations

import re

from ..core.config import Site
from ..domain.models import FrameAnalysis, FramePacket
from .base import PerceptionError
from .vocabulary import has, read_phrase


class TextPerception:
    """Parses descriptions with a fixed vocabulary."""

    name = "text"

    def __init__(self, site: Site) -> None:
        self.site = site

    def zone_in(self, phrase: str) -> str | None:
        """The zone a phrase names, trying full names before aliases."""
        text = phrase.lower()
        for zone in self.site.zones:
            if has(zone.name, text):
                return zone.id
        return next((z.id for z in self.site.zones if any(has(a, text) for a in z.aliases)), None)

    async def analyse(self, packet: FramePacket) -> FrameAnalysis:
        """Read one description. Phrases are separated by semicolons."""
        if not packet.description:
            raise PerceptionError("frame has no text description")
        body = re.sub(r"^\s*frame\s*\d+\s*:\s*", "", packet.description, flags=re.I)
        boxes = packet.boxes or []
        detections = []
        for i, phrase in enumerate(p for p in re.split(r";|\.\s+", body) if p.strip()):
            if found := read_phrase(phrase, boxes[i] if i < len(boxes) else None):
                found.zone = self.zone_in(phrase)
                detections.append(found)
        return FrameAnalysis(caption=body.strip(), detections=detections, provider=self.name)
