"""Mirage (Cactus Compute, 51M parameters, Apache 2.0): the cheap look at every frame.

Weights download from Hugging Face on first use. It names objects freely, so labels are mapped onto
our vocabulary and anything unmapped is kept as "unknown" instead of being dropped.
"""

from __future__ import annotations

import asyncio
import os
from typing import Any

from ..domain.models import Box, Detection, FrameAnalysis, FramePacket
from .base import PerceptionError
from .vocabulary import find_activity, read_phrase


def convert(record: dict) -> FrameAnalysis:
    """Mirage's JSON (boxes on a 0-1000 scale) to our types."""
    actions: dict = {}
    for event in record.get("events") or []:
        actions.setdefault(event.get("actor"), str(event.get("action", "")))
    detections = []
    for item in record.get("objects") or []:
        name = str(item.get("name") or "object")
        details = item.get("description") or {}
        text = " ".join([*(str(v) for v in details.values()), name]) if isinstance(details, dict) else f"{details} {name}"
        raw = item.get("bbox")
        box = Box(**dict(zip(("x1", "y1", "x2", "y2"), (v / 1000 for v in raw), strict=True))) if raw and len(raw) == 4 else None
        score = float(item.get("score") or 0.5)
        # Let the object's own name decide the category; attributes only add colour and make.
        found = read_phrase(name, box, score)
        if found is None:
            found = Detection(category="unknown", label=name.lower(), box=box, confidence=score)
        elif richer := read_phrase(text, box, score):
            found.color = found.color or (richer.color if found.category in ("vehicle", "item") else None)
            found.make_model = found.make_model or (richer.make_model if found.category == "vehicle" else None)
        found.activity = find_activity(f"{actions.get(item.get('id'), '')} {text}".lower())
        detections.append(found)
    scene = record.get("scene") or {}
    caption = "; ".join(str(v) for v in scene.values() if v) if isinstance(scene, dict) else str(scene)
    signs = [t["string"] for t in record.get("text") or [] if t.get("string")]
    if signs:
        caption += f" (reads: {', '.join(signs[:4])})"
    return FrameAnalysis(caption=caption.strip() or "; ".join(d.name for d in detections) or "No objects found",
                         detections=detections, provider="mirage")


class MiragePerception:
    """Runs Mirage in this process, one frame at a time."""

    name = "mirage"

    def __init__(self, min_confidence: float = 0.35) -> None:
        self.min_confidence = min_confidence
        self._model: Any = None
        self._lock = asyncio.Lock()

    async def load(self) -> None:
        """Load the weights once, however many frames are waiting."""
        async with self._lock:
            if self._model is None:
                os.environ.setdefault("CACTUS_TELEMETRY", "0")
                try:
                    import cactus

                    self._model = await asyncio.to_thread(cactus.Mirage)
                except Exception as exc:
                    raise PerceptionError(f"Mirage is unavailable: {exc}") from exc

    async def analyse(self, packet: FramePacket) -> FrameAnalysis:
        """Describe one frame."""
        if packet.image is None:
            raise PerceptionError("frame has no image")
        await self.load()
        try:
            record = await asyncio.to_thread(self._model.describe, packet.image, options={"conf": self.min_confidence})
            return convert(record)
        except Exception as exc:
            raise PerceptionError(f"Mirage failed: {exc}") from exc
