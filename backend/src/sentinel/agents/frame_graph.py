"""The per-frame agent, as a LangGraph graph.

    look -> (careful look?) -> locate_and_track -> remember -> judge -> record

One graph instance serves one mission and holds that mission's tracker, memory and rules, which is
how context carries across the whole video.
"""

from __future__ import annotations

from typing import TypedDict, cast

import cv2
import numpy as np
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from ..core.config import Settings, Site
from ..domain.models import Alert, Entity, Event, FrameAnalysis, FramePacket, FrameRecord
from ..kernels.geometry import change_score
from ..perception.router import PerceptionRouter
from ..rules.engine import Rule, RuleEngine
from ..storage.repository import Repository
from ..tracking.memory import Memory
from ..tracking.tracker import Track, Tracker


class FrameState(TypedDict, total=False):
    """What the graph's steps pass to each other. Each step fills in its own keys."""

    packet: FramePacket
    change: float
    analysis: FrameAnalysis
    tracks: list[Track]
    events: list[Event]
    entities: list[Entity]
    alerts: list[Alert]
    record: FrameRecord


class FrameAnalyst:
    """Analyses one mission's frames in order."""

    def __init__(self, mission: str, settings: Settings, site: Site, rules: list[Rule], router: PerceptionRouter, repo: Repository) -> None:
        self.mission, self.router, self.repo = mission, router, repo
        self.tracker = Tracker(mission, site)
        self.memory = Memory(mission, site)
        self.rules = RuleEngine(mission, site, rules)
        self._thumb: np.ndarray | None = None
        self.graph = self._build()

    def _build(self) -> CompiledStateGraph:
        """Wire the steps together. The only branch is whether to take a careful look."""
        g = StateGraph(FrameState)
        g.add_node("look", self.look)
        g.add_node("careful_look", self.careful_look)
        g.add_node("locate_and_track", self.locate_and_track)
        g.add_node("remember", self.remember)
        g.add_node("judge", self.judge)
        g.add_node("record", self.record)
        g.add_edge(START, "look")
        g.add_conditional_edges("look", self.route, ["careful_look", "locate_and_track"])
        g.add_edge("careful_look", "locate_and_track")
        g.add_edge("locate_and_track", "remember")
        g.add_edge("remember", "judge")
        g.add_edge("judge", "record")
        g.add_edge("record", END)
        return g.compile(name="frame-analyst")

    async def look(self, state: FrameState) -> FrameState:
        """Take the quick look, and measure how much the scene changed."""
        packet, change = state["packet"], 0.0
        if packet.image is not None:
            thumb = cv2.resize(cv2.cvtColor(packet.image, cv2.COLOR_RGB2GRAY), (64, 36), interpolation=cv2.INTER_AREA)
            change = change_score(self._thumb, thumb)
            self._thumb = thumb
        return {"analysis": await self.router.quick(packet), "change": change}

    def route(self, state: FrameState) -> str:
        """Choose the next step after the quick look."""
        careful = self.router.needs_careful_look(state["packet"], state["analysis"], state["change"])
        return "careful_look" if careful else "locate_and_track"

    async def careful_look(self, state: FrameState) -> FrameState:
        """Ask the larger vision model about this frame."""
        return {"analysis": await self.router.careful(state["packet"], state["analysis"])}

    async def locate_and_track(self, state: FrameState) -> FrameState:
        """Place detections on the ground and match them to known tracks."""
        found = state["analysis"].detections
        self.tracker.locate(state["packet"], found)
        tracks, events = self.tracker.update(state["packet"], found)
        return {"tracks": tracks, "events": events}

    async def remember(self, state: FrameState) -> FrameState:
        """Attach tracks to objects remembered from earlier in the mission."""
        return {"entities": self.memory.update(state["tracks"], state["events"], state["packet"].index)}

    async def judge(self, state: FrameState) -> FrameState:
        """Check the alert rules."""
        return {"alerts": self.rules.evaluate(state["packet"], state["tracks"], self.memory)}

    async def record(self, state: FrameState) -> FrameState:
        """Write everything about this frame to the database."""
        p, a = state["packet"], state["analysis"]
        record = FrameRecord(mission=self.mission, index=p.index, ts=p.ts, caption=a.caption, provider=a.provider, degraded=a.degraded,
                             detections=a.detections, telemetry=p.telemetry, has_image=p.image is not None, change=round(state["change"], 3))
        await self.repo.save_frame(record, state["events"], state["alerts"], state["entities"])
        return {"record": record}

    async def run(self, packet: FramePacket) -> FrameState:
        """Send one frame through the graph and return the final state."""
        state = await self.graph.ainvoke({"packet": packet}, {"run_name": f"frame-{packet.index}", "metadata": {"mission": self.mission}})
        return cast(FrameState, state)
