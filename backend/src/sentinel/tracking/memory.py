"""Remembers objects across the whole mission, so a second visit is recognised as one.

Vehicles are matched by colour and make, which means two identical trucks count as one. People are
never linked between visits: clothing is weak evidence and a wrong link would be a false accusation.
"""

from __future__ import annotations

from datetime import date, timedelta

from ..core.config import Site
from ..domain.models import Entity, Event
from .tracker import Track

VISIT_GAP = timedelta(minutes=10)


class Memory:
    """Links tracks to objects and counts their visits and entries."""

    def __init__(self, mission: str, site: Site) -> None:
        self.mission, self.site = mission, site
        self.entities: dict[str, Entity] = {}
        self._next = 1

    def _find(self, track: Track) -> Entity | None:
        """An earlier vehicle this track looks the same as."""
        if track.category != "vehicle":
            return None
        color = track.colors.most_common(1)[0][0] if track.colors else None
        make = track.makes.most_common(1)[0][0] if track.makes else None
        if not color:
            return None
        for e in self.entities.values():
            same = e.make_model == make if make or e.make_model else e.name.lower().endswith(track.detection.label)
            if e.category == "vehicle" and e.color == color and same and e.last_seen < track.first_seen:
                return e
        return None

    def update(self, tracks: list[Track], events: list[Event], frame: int) -> list[Entity]:
        """Attach tracks to entities and return the entities that changed."""
        entered = {e.track_id: e for e in events if e.kind == "entered"}
        changed = []
        for track in tracks:
            if track.category == "unknown":
                continue
            entity = self.entities.get(track.entity_id or "")
            if entity is None:
                entity = self._find(track)
                if entity and track.first_seen - entity.last_seen > VISIT_GAP:
                    entity.sightings += 1
            if entity is None:
                entity = Entity(id=f"{self.mission}_E{self._next}", mission=self.mission, category=track.category,
                                name=track.name, first_seen=track.first_seen, last_seen=track.last_seen)
                self._next += 1
                self.entities[entity.id] = entity
            track.entity_id = track.detection.entity_id = entity.id
            entity.name, entity.last_seen = track.name, track.last_seen
            entity.color = track.colors.most_common(1)[0][0] if track.colors else entity.color
            entity.make_model = track.makes.most_common(1)[0][0] if track.makes else entity.make_model
            entity.frames.append(frame)
            if track.detection.zone and track.detection.zone not in entity.zones:
                entity.zones.append(track.detection.zone)
            if track.id in entered:
                entity.entries += 1
                entity.entry_times.append(entered[track.id].ts)
            changed.append(entity)
        ids = {t.id: t.entity_id for t in tracks}
        for event in events:
            event.entity_id = ids.get(event.track_id)
        return changed

    def entries_on(self, entity_id: str | None, day: date) -> int:
        """How many times an object entered on a given day."""
        entity = self.entities.get(entity_id or "")
        return sum(t.astimezone(self.site.tz).date() == day for t in entity.entry_times) if entity else 0
