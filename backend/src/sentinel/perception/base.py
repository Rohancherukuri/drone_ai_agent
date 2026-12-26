"""The interface every perception provider implements."""

from __future__ import annotations

from typing import Protocol

from ..domain.models import FrameAnalysis, FramePacket


class PerceptionError(RuntimeError):
    """The provider could not analyse this frame. The caller may try another provider."""


class Perception(Protocol):
    """Anything that can describe a frame."""

    name: str

    async def analyse(self, packet: FramePacket) -> FrameAnalysis:
        """Describe one frame, or raise PerceptionError."""
        ...
