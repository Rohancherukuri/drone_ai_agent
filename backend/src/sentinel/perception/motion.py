"""Last resort when no vision model is reachable: find what moved between two frames.

It cancels camera motion with a homography, then boxes the remaining differences. It cannot tell a
person from a truck, so detections are "unknown" and object rules will not fire on them.
"""

from __future__ import annotations

import asyncio

import cv2
import numpy as np

from ..domain.models import Box, Detection, FrameAnalysis, FramePacket
from .base import PerceptionError

W, H = 640, 360


class MotionPerception:
    """Compares each frame with the one before."""

    name = "motion"

    def __init__(self) -> None:
        self._previous: np.ndarray | None = None
        # ORB was tried first and aligned grass so poorly that fences and trees looked like movement.
        self._sift = cv2.SIFT_create(1500, contrastThreshold=0.01)  # type: ignore[attr-defined]  # missing from the stubs

    def _align(self, a: np.ndarray, b: np.ndarray) -> np.ndarray | None:
        """The homography that moves frame `a` onto frame `b`, or None if they do not match."""
        ka, da = self._sift.detectAndCompute(a, None)
        kb, db = self._sift.detectAndCompute(b, None)
        if da is None or db is None or len(db) < 2:
            return None
        pairs = [p for p in cv2.BFMatcher().knnMatch(da, db, k=2) if len(p) == 2]
        good = [m for m, second in pairs if m.distance < 0.75 * second.distance]
        if len(good) < 12:
            return None
        src = np.array([ka[m.queryIdx].pt for m in good], np.float32)
        dst = np.array([kb[m.trainIdx].pt for m in good], np.float32)
        homography, mask = cv2.findHomography(src, dst, cv2.RANSAC, 1.5)
        return homography if homography is not None and mask.sum() >= 12 else None

    def _detect(self, rgb: np.ndarray) -> tuple[list[Detection], str]:
        """Boxes around what moved, and a caption."""
        grey = cv2.GaussianBlur(cv2.cvtColor(cv2.resize(rgb, (W, H)), cv2.COLOR_RGB2GRAY), (5, 5), 0)
        previous, self._previous = self._previous, grey
        if previous is None:
            return [], "First frame, nothing to compare yet"
        homography = self._align(previous, grey)
        if homography is None:
            return [], "The view changed too much to look for movement"
        moved = cv2.absdiff(cv2.warpPerspective(previous, homography, (W, H)), grey)
        valid = cv2.erode(cv2.warpPerspective(np.full((H, W), 255, np.uint8), homography, (W, H)), np.ones((9, 9)))
        mask = cv2.dilate(((moved > 28) & (valid > 0)).astype(np.uint8), np.ones((13, 13)))
        blobs: list[Box] = []
        for x, y, w, h, area in cv2.connectedComponentsWithStats(mask)[2][1:]:
            if 260 <= area <= W * H * 0.2:  # one stray pixel grows to 169 after dilation
                blobs.append(Box(x1=x / W, y1=y / H, x2=(x + w) / W, y2=(y + h) / H))
        blobs.sort(key=lambda b: -(b.x2 - b.x1) * (b.y2 - b.y1))
        found = [Detection(category="unknown", label="moving object", confidence=0.3, box=b) for b in blobs[:10]]
        return found, f"{len(found)} moving object{'s' * (len(found) != 1)}" if found else "No movement"

    async def analyse(self, packet: FramePacket) -> FrameAnalysis:
        """Describe one frame by what moved."""
        if packet.image is None:
            raise PerceptionError("frame has no image")
        found, caption = await asyncio.to_thread(self._detect, packet.image)
        return FrameAnalysis(caption=caption, detections=found, provider=self.name,
                             degraded="Movement only: no vision model is available, so objects are not identified.")
