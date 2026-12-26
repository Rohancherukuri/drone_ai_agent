"""Real footage: samples a video file and pairs each frame with the nearest telemetry row."""

from __future__ import annotations

import asyncio
import csv
import math
from bisect import bisect_left
from collections.abc import AsyncIterator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from ..core.config import Site
from ..domain.models import FramePacket, Telemetry


def read_telemetry(path: Path, site: Site, start: datetime) -> list[tuple[float, Telemetry]]:
    """CSV with a `t` column in seconds from the start of the video, and either x,y or lat,lon.

    Optional: alt_m, heading_deg, pitch_deg, battery_pct, link_pct, speed_mps.
    """
    rows = []
    with path.open(newline="", encoding="utf-8-sig") as f:
        for number, row in enumerate(csv.DictReader(f), 2):
            try:
                t = float(row["t"])
                if row.get("lat"):
                    lat0, lon0 = site.origin
                    x = (float(row["lon"]) - lon0) * 111_320 * math.cos(math.radians(lat0))
                    y = (float(row["lat"]) - lat0) * 110_574
                else:
                    x, y = float(row["x"]), float(row["y"])
                extra: dict[str, Any] = {k: float(row[k]) for k in ("heading_deg", "pitch_deg", "battery_pct", "link_pct", "speed_mps") if row.get(k)}
                rows.append((t, Telemetry(ts=start + timedelta(seconds=t), x=x, y=y, alt_m=float(row.get("alt_m") or 30), **extra)))
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(f"telemetry row {number} is not readable: {exc}") from exc
    return sorted(rows, key=lambda r: r[0])


class VideoSource:
    """Reads a video file at a steady sampling rate."""

    def __init__(self, path: Path, start: datetime, telemetry: list[tuple[float, Telemetry]] | None = None,
                 fps: float = 1.0, max_seconds: float = 600) -> None:
        self.path, self.start, self.telemetry, self.fps, self.max_seconds = path, start, telemetry or [], fps, max_seconds
        capture = cv2.VideoCapture(str(path))
        self.native = capture.get(cv2.CAP_PROP_FPS) or 25
        count = capture.get(cv2.CAP_PROP_FRAME_COUNT)
        opened = capture.isOpened()
        capture.release()
        if not opened:
            raise ValueError("the file could not be opened as a video")
        self.step = max(1, round(self.native / fps))
        seconds = min(count / self.native, max_seconds) if count > 0 else 0
        self.total: int | None = math.ceil(seconds * self.native / self.step) if seconds else None

    def _nearest(self, t: float) -> Telemetry | None:
        """The telemetry row closest to second `t`, if within two seconds."""
        if not self.telemetry:
            return None
        i = bisect_left([r[0] for r in self.telemetry], t)
        near = min(self.telemetry[max(0, i - 1) : i + 1], key=lambda r: abs(r[0] - t))
        return near[1] if abs(near[0] - t) <= 2 else None

    async def __aiter__(self) -> AsyncIterator[FramePacket]:
        capture = cv2.VideoCapture(str(self.path))

        def next_sample(skip: int) -> np.ndarray | None:
            """Skip some frames without decoding them, then decode one."""
            for _ in range(skip):
                if not capture.grab():
                    return None
            ok, frame = capture.read()
            return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB) if ok else None

        try:
            index = 0
            while True:
                t = index * self.step / self.native
                image = await asyncio.to_thread(next_sample, self.step - 1 if index else 0)
                if image is None or t > self.max_seconds:
                    break
                index += 1
                yield FramePacket(index=index, ts=self.start + timedelta(seconds=t), telemetry=self._nearest(t), image=image)
            if index == 0:
                raise ValueError("the video has no readable frames")
        finally:
            capture.release()
