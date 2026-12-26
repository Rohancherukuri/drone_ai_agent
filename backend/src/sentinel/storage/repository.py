"""All SurrealDB access. The rest of the code only sees domain models."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from surrealdb import AsyncSurreal, RecordID

from ..core.config import Settings
from ..core.embeddings import Embedder
from ..domain.models import Alert, Entity, Event, FrameRecord, Mission, Review
from ..logs import get_logger

log = get_logger(__name__)
SCHEMA = Path(__file__).with_name("schema.surql")
TABLES = ("frame", "event", "alert", "entity")


def _clean(row: dict[str, Any]) -> dict[str, Any]:
    """Drop database-only fields and turn the record id back into our own id."""
    row = {k: v for k, v in row.items() if k not in ("embedding", "labels", "colors")}
    if isinstance(row.get("id"), RecordID):
        row["id"] = str(row["id"].id)
    return row


class Repository:
    """Reads and writes missions, frames, events, alerts and objects."""

    def __init__(self, settings: Settings, embedder: Embedder) -> None:
        self.s, self.embedder = settings, embedder
        self._db: Any = None
        self._lock = asyncio.Lock()

    async def connect(self, attempts: int = 1) -> None:
        """Connect and apply the schema, retrying while the server starts."""
        for attempt in range(1, attempts + 1):
            try:
                db = AsyncSurreal(self.s.surreal_url)
                await db.connect()
                if self.s.surreal_url.startswith(("ws", "http")):
                    await db.signin({"username": self.s.surreal_user, "password": self.s.surreal_pass})
                await db.use(self.s.surreal_ns, self.s.surreal_db)
                self._db = db
                await self._db.query(SCHEMA.read_text("utf-8"))
                return
            except Exception:
                if attempt == attempts:
                    raise
                log.warning("SurrealDB is not ready", attempt=attempt, attempts=attempts)
                await asyncio.sleep(2)

    async def close(self) -> None:
        """Close the connection."""
        if self._db is not None:
            await self._db.close()

    async def _query(self, sql: str, **values: Any) -> list[dict]:
        """Run one statement. Reconnects once if the socket dropped; every write here is idempotent."""
        try:
            result = await self._db.query(sql, values)
        except (ConnectionError, OSError) as exc:
            await self._reconnect(exc)
            result = await self._db.query(sql, values)
        except Exception as exc:
            if "ConnectionClosed" not in type(exc).__name__ and "ConnectionUnavailable" not in type(exc).__name__:
                raise
            await self._reconnect(exc)
            result = await self._db.query(sql, values)
        rows = result[-1] if result else []
        return rows if isinstance(rows, list) else [rows] if rows else []

    async def _reconnect(self, exc: Exception) -> None:
        """Reconnect once, even if several queries fail together."""
        old = self._db
        async with self._lock:
            if self._db is old:
                log.warning("Reconnecting to SurrealDB", error=type(exc).__name__)
                await self.connect(attempts=5)

    async def ping(self) -> bool:
        """Whether the database answers."""
        try:
            return (await self._db.query("RETURN 1"))[0] == 1
        except Exception:
            return False

    # Missions

    async def save_mission(self, m: Mission) -> None:
        """Create or replace a mission."""
        await self._query("UPSERT type::record('mission', $id) CONTENT $c", id=m.id, c=m.model_dump(exclude={"id"}))

    async def mission(self, mission_id: str) -> Mission | None:
        """One mission, or None."""
        rows = await self._query("SELECT * FROM type::record('mission', $id)", id=mission_id)
        return Mission.model_validate(_clean(rows[0])) if rows else None

    async def missions(self, limit: int = 30) -> list[Mission]:
        """Missions, newest first."""
        rows = await self._query("SELECT * FROM mission ORDER BY created_at DESC LIMIT $n", n=limit)
        return [Mission.model_validate(_clean(r)) for r in rows]

    async def clear(self, mission_id: str, drop: bool = False) -> None:
        """Remove a mission's results, so running it again starts clean."""
        await self._query("DELETE seen_in WHERE in.mission = $m", m=mission_id)
        for table in TABLES:
            await self._query(f"DELETE {table} WHERE mission = $m", m=mission_id)
        if drop:
            await self._query("DELETE type::record('mission', $m)", m=mission_id)

    # Writing one frame's results

    async def save_frame(self, record: FrameRecord, events: list[Event], alerts: list[Alert], entities: list[Entity]) -> None:
        """Write a frame and everything found in it. Fixed ids make a repeat harmless."""
        # "pickup truck" is stored as itself and as "pickup" and "truck", so either word finds it.
        labels = sorted({d.category for d in record.detections} | {d.label for d in record.detections}
                        | {word for d in record.detections for word in d.label.split()}
                        | {d.make_model.lower() for d in record.detections if d.make_model})
        zones = sorted({d.zone for d in record.detections if d.zone})
        vector = (await self.embedder.embed([record.caption]))[0]
        row = record.model_dump(exclude={"score"}) | {
            "labels": labels, "colors": sorted({d.color for d in record.detections if d.color}), "zones": zones, "embedding": vector}
        await self._query("UPSERT type::record('frame', $id) CONTENT $c", id=f"{record.mission}_{record.index}", c=row)
        for table, items in (("entity", entities), ("event", events), ("alert", alerts)):
            for item in items:
                await self._query(f"UPSERT type::record('{table}', $id) CONTENT $c", id=item.id, c=item.model_dump(exclude={"id"}))
        for e in entities:
            await self._query(
                "INSERT RELATION INTO seen_in {id: $id, in: type::record('entity', $e), out: type::record('frame', $f)} ON DUPLICATE KEY UPDATE id = id",
                id=f"{e.id}_{record.index}", e=e.id, f=f"{record.mission}_{record.index}")

    # Frame index

    @staticmethod
    def _filters(mission: str, label: str | None, color: str | None, zone: str | None, start: datetime | None,
                 end: datetime | None, entity: str | None) -> tuple[str, dict]:
        """Build the WHERE clause. Values are always passed separately, never pasted in."""
        where = ["mission = $mission"]
        values: dict[str, Any] = {"mission": mission}
        for name, value, clause in (
            ("label", label.lower() if label else None, "labels CONTAINS $label"),
            ("color", color, "colors CONTAINS $color"),
            ("zone", zone, "zones CONTAINS $zone"),
            ("start", start, "ts >= $start"),
            ("end", end, "ts <= $end"),
        ):
            if value is not None:
                where.append(clause)
                values[name] = value.astimezone(UTC) if isinstance(value, datetime) else value
        if entity:
            where.append("id IN (SELECT VALUE ->seen_in->frame FROM ONLY type::record('entity', $entity))")
            values["entity"] = entity
        return " AND ".join(where), values

    async def frames(self, mission: str, *, label: str | None = None, color: str | None = None, zone: str | None = None,
                     start: datetime | None = None, end: datetime | None = None, entity: str | None = None,
                     text: str | None = None, limit: int = 60, offset: int = 0) -> list[FrameRecord]:
        """Exact filters by time and object; with `text`, ranked by words and meaning together."""
        where, values = self._filters(mission, label, color, zone, start, end, entity)
        if not text:
            rows = await self._query(f"SELECT * OMIT embedding FROM frame WHERE {where} ORDER BY index LIMIT $n START $o", **values, n=limit, o=offset)
            return [FrameRecord.model_validate(_clean(r)) for r in rows]
        depth = max(limit, 40)
        words = await self._query(
            f"SELECT id, index, search::score(1) AS s FROM frame WHERE caption @1,OR@ $q AND {where} ORDER BY s DESC LIMIT $n", **values, q=text, n=depth)
        vector = (await self.embedder.embed([text]))[0]
        near = await self._query(
            f"SELECT id, index, vector::distance::knn() AS s FROM frame WHERE embedding <|{depth},120|> $v AND {where} ORDER BY s", **values, v=vector)
        # Reciprocal rank fusion: a frame scores well by ranking high in either list.
        score: dict[str, float] = {}
        for ranked in (words, near):
            for rank, row in enumerate(ranked):
                key = str(row["id"].id)
                score[key] = score.get(key, 0) + 1 / (60 + rank)
        best = sorted(score, key=lambda k: -score[k])[offset : offset + limit]
        if not best:
            return []
        rows = await self._query("SELECT * OMIT embedding FROM frame WHERE id IN $ids", ids=[RecordID("frame", b) for b in best])
        found = {str(r["id"].id): FrameRecord.model_validate(_clean(r) | {"score": round(score[str(r["id"].id)], 4)}) for r in rows}
        return [found[b] for b in best if b in found]

    async def frame(self, mission: str, index: int) -> FrameRecord | None:
        """One frame, or None."""
        rows = await self._query("SELECT * OMIT embedding FROM type::record('frame', $id)", id=f"{mission}_{index}")
        return FrameRecord.model_validate(_clean(rows[0])) if rows else None

    # Everything else

    async def events(self, mission: str, limit: int = 1000) -> list[Event]:
        """The log, in time order."""
        rows = await self._query("SELECT * FROM event WHERE mission = $m ORDER BY ts, id LIMIT $n", m=mission, n=limit)
        return [Event.model_validate(_clean(r)) for r in rows]

    async def alerts(self, mission: str) -> list[Alert]:
        """Alerts, in time order."""
        rows = await self._query("SELECT * FROM alert WHERE mission = $m ORDER BY ts, id", m=mission)
        return [Alert.model_validate(_clean(r)) for r in rows]

    async def alert(self, alert_id: str) -> Alert | None:
        """One alert, or None."""
        rows = await self._query("SELECT * FROM type::record('alert', $id)", id=alert_id)
        return Alert.model_validate(_clean(rows[0])) if rows else None

    async def acknowledge(self, alert_id: str) -> None:
        """Mark an alert as seen by a person."""
        await self._query("UPDATE type::record('alert', $id) SET status = 'acknowledged'", id=alert_id)

    async def save_review(self, alert_id: str, review: Review) -> None:
        """Attach the crew's review to an alert."""
        await self._query("UPDATE type::record('alert', $id) SET review = $r", id=alert_id, r=review.model_dump())

    async def missions_awaiting_review(self) -> list[str]:
        """Missions with alerts that no crew has looked at, for example after a restart."""
        rows = await self._query("SELECT mission FROM alert WHERE !review GROUP BY mission")
        return [r["mission"] for r in rows]

    async def entities(self, mission: str) -> list[Entity]:
        """Every remembered object, in order of appearance."""
        rows = await self._query("SELECT * FROM entity WHERE mission = $m ORDER BY first_seen", m=mission)
        return [Entity.model_validate(_clean(r)) for r in rows]
