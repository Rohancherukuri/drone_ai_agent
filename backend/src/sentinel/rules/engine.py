"""Deterministic alert rules. Same frames in, same alerts out, with the reason attached."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, time
from pathlib import Path
from typing import Literal

import numpy as np
import yaml
from pydantic import BaseModel, ConfigDict, model_validator

from ..core.config import Site
from ..domain.models import Alert, Category, FramePacket, Severity
from ..tracking.memory import Memory
from ..tracking.tracker import Track


class When(BaseModel):
    """The conditions of a rule. All that are set must hold."""

    model_config = ConfigDict(extra="forbid")

    category: Category | None = None
    zones: list[str] | None = None
    zone_kinds: list[str] | None = None
    activities: list[str] | None = None
    hours: str | None = None  # "22:00-06:00", site time, may cross midnight
    dwell_s: float | None = None
    stationary_s: float | None = None
    unattended_radius_m: float | None = None
    entries_today: int | None = None
    min_count: int | None = None
    field: Literal["battery_pct", "link_pct", "alt_m", "speed_mps"] | None = None
    below: float | None = None
    above: float | None = None
    outside_site_m: float | None = None

    def in_hours(self, moment: time) -> bool:
        """Whether a site time is inside the rule's hours."""
        if not self.hours:
            return True
        start, end = (time.fromisoformat(p) for p in self.hours.split("-"))
        return start <= moment < end if start <= end else moment >= start or moment < end


class Rule(BaseModel):
    """One alert rule from `rules.yaml`."""

    model_config = ConfigDict(extra="forbid")

    id: str
    title: str
    severity: Severity
    scope: Literal["track", "frame", "telemetry"] = "track"
    when: When
    message: str
    recommend: str

    @model_validator(mode="after")
    def check(self) -> Rule:
        """Catch rules that could never fire."""
        self.when.in_hours(time(0))
        if self.scope == "telemetry" and self.when.outside_site_m is None:
            if self.when.field is None or (self.when.below is None and self.when.above is None):
                raise ValueError(f"rule {self.id}: a telemetry rule needs a field and a limit")
        if self.scope == "frame" and self.when.min_count is None:
            raise ValueError(f"rule {self.id}: a frame rule needs min_count")
        return self


def load_rules(path: Path, site: Site) -> list[Rule]:
    """Read and validate the rules. A mistake stops start-up with a clear message."""
    rules = [Rule.model_validate(r) for r in yaml.safe_load(path.read_text("utf-8"))["rules"]]
    if len({r.id for r in rules}) != len(rules):
        raise ValueError("rule ids must be unique")
    known = {z.id for z in site.zones}
    for rule in rules:
        if unknown := set(rule.when.zones or []) - known:
            raise ValueError(f"rule {rule.id} names unknown zones: {sorted(unknown)}")
    return rules


def duration(seconds: float) -> str:
    """Seconds as words."""
    return f"{seconds:.0f} seconds" if seconds < 120 else f"{seconds / 60:.0f} minutes"


class RuleEngine:
    """Checks the rules against each frame and remembers which have fired."""

    def __init__(self, mission: str, site: Site, rules: list[Rule]) -> None:
        self.mission, self.site, self.rules = mission, site, rules
        self._fired: set[tuple] = set()

    def evaluate(self, packet: FramePacket, tracks: list[Track], memory: Memory) -> list[Alert]:
        """New alerts for this frame."""
        local = packet.ts.astimezone(self.site.tz)
        alerts = []
        for rule in self.rules:
            if not rule.when.in_hours(local.time()):
                continue
            check = {"track": self._tracks, "frame": self._frame, "telemetry": self._telemetry}[rule.scope]
            alerts += check(rule, packet, local, tracks, memory)
        return alerts

    def _place(self, rule: Rule, zone_id: str | None) -> bool:
        """Whether a zone satisfies the rule's place conditions."""
        zone, w = self.site.zone(zone_id), rule.when
        if w.zones is not None and zone_id not in w.zones:
            return False
        return w.zone_kinds is None or (zone is not None and zone.kind in w.zone_kinds)

    def _tracks(self, rule: Rule, packet: FramePacket, local: datetime, tracks: list[Track], memory: Memory) -> list[Alert]:
        """Check a rule against each tracked object."""
        w, alerts = rule.when, []
        for track in tracks:
            key: tuple = (rule.id, track.id)
            if key in self._fired or (w.category and track.category != w.category) or not self._place(rule, track.zone):
                continue
            why = []
            if w.zones or w.zone_kinds:
                why.append(f"at {self.site.zone_name(track.zone)}")
            if w.hours:
                why.append(f"between {w.hours.replace('-', ' and ')}")
            if w.activities:
                if track.activity not in w.activities:
                    continue
                why.append(f"seen {track.activity}")
            if w.dwell_s is not None:
                if track.dwell() < w.dwell_s:
                    continue
                why.append(f"stayed {duration(track.dwell())} (limit {duration(w.dwell_s)})")
            if w.stationary_s is not None:
                if track.still() < w.stationary_s:
                    continue
                why.append(f"not moved for {duration(track.still())} (limit {duration(w.stationary_s)})")
            if w.unattended_radius_m is not None:
                near = [t for t in tracks if t.category == "person" and np.linalg.norm(t.position - track.position) <= w.unattended_radius_m]
                if near:
                    continue
                why.append(f"nobody within {w.unattended_radius_m:g} m")
            entries = memory.entries_on(track.entity_id, local.date())
            if w.entries_today is not None:
                # Keyed by entity and count so a vehicle alerts on each further entry, not on each track.
                key = (rule.id, track.entity_id, entries)
                if entries < w.entries_today or key in self._fired:
                    continue
                why.append(f"{entries} entries recorded today")
            self._fired.add(key)
            values = {"object": track.name, "zone": self.site.zone_name(track.zone), "dwell": duration(track.dwell()), "entries": entries}
            evidence = track.zone_frames if w.dwell_s or w.stationary_s else track.frames[-3:]
            if packet.index not in evidence:
                evidence = [*evidence, packet.index]
            alerts.append(self._alert(rule, packet, local, values, why or ["object seen"], track.zone, evidence, track))
        return alerts

    def _frame(self, rule: Rule, packet: FramePacket, local: datetime, tracks: list[Track], memory: Memory) -> list[Alert]:
        """Check a rule that counts objects in one place."""
        groups = defaultdict(list)
        for t in tracks:
            if (rule.when.category is None or t.category == rule.when.category) and self._place(rule, t.zone):
                groups[t.zone].append(t)
        alerts = []
        for zone, members in groups.items():
            key = (rule.id, zone, packet.ts.replace(minute=0, second=0, microsecond=0))
            if len(members) >= (rule.when.min_count or 0) and key not in self._fired:
                self._fired.add(key)
                alerts.append(self._alert(rule, packet, local, {"count": len(members), "zone": self.site.zone_name(zone)},
                                          [f"{len(members)} in view (limit {rule.when.min_count})"], zone, [packet.index]))
        return alerts

    def _telemetry(self, rule: Rule, packet: FramePacket, local: datetime, tracks: list[Track], memory: Memory) -> list[Alert]:
        """Check a rule about the drone itself."""
        t, w = packet.telemetry, rule.when
        if t is None:
            return []
        if w.outside_site_m is not None:
            value = max(-t.x, t.x - self.site.size_m[0], -t.y, t.y - self.site.size_m[1], 0)
            hit, why = value > w.outside_site_m, f"{value:.0f} m past the boundary (limit {w.outside_site_m:g} m)"
        else:
            value = getattr(t, w.field or "battery_pct")
            hit = (w.below is not None and value < w.below) or (w.above is not None and value > w.above)
            why = f"{w.field} is {value:g} (limit {w.below if w.below is not None else w.above:g})"
        key = (rule.id, t.drone_id)
        if not hit:
            self._fired.discard(key)  # re-arm once the reading recovers
            return []
        if key in self._fired:
            return []
        self._fired.add(key)
        return [self._alert(rule, packet, local, {"value": int(value)}, [why], None, [packet.index])]

    def _alert(self, rule: Rule, packet: FramePacket, local: datetime, values: dict, why: list[str], zone: str | None,
               evidence: list[int], track: Track | None = None) -> Alert:
        """Fill in the rule's message and build the alert."""
        values = {"time": local.strftime("%H:%M"), "zone": "", **values}
        subject = track.id if track else zone or "drone"
        return Alert(id=f"{self.mission}_{rule.id}_{subject}_{packet.index}", mission=self.mission, ts=packet.ts, frame=packet.index,
                     rule_id=rule.id, title=rule.title, severity=rule.severity, text=rule.message.format(**values),
                     recommendation=rule.recommend.format(**values), why="; ".join(why), zone=zone,
                     track_id=track.id if track else None, entity_id=track.entity_id if track else None, evidence=evidence[-40:])
