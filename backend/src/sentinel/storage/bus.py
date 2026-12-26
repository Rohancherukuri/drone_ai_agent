"""Work queue, live updates, short-lived cache and rate limits.

RedisBus is for running the API and workers separately. MemoryBus does the same job inside one
process, for tests and single-container demos.
"""

from __future__ import annotations

import asyncio
import json
import socket
import time
import uuid
from collections import defaultdict
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Any, Protocol

import redis.asyncio as redis
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import ResponseError
from redis.exceptions import TimeoutError as RedisTimeoutError

from ..logs import get_logger
from ..logs.writer import describe

log = get_logger(__name__)
JOBS, GROUP = "sentinel:jobs", "analysts"
Handler = Callable[[str], Awaitable[None]]


class Bus(Protocol):
    """What the rest of the code needs from a queue and cache."""

    async def enqueue(self, mission: str) -> None:
        """Queue a mission for analysis."""
        ...

    async def work(self, handler: Handler) -> None:
        """Take queued missions one at a time, for ever."""
        ...

    async def publish(self, mission: str, message: dict) -> None:
        """Send an update to everyone watching a mission."""
        ...

    def subscribe(self, mission: str) -> AbstractAsyncContextManager[AsyncIterator[dict]]:
        """Receive a mission's updates while the context is open."""
        ...

    async def push_frame(self, mission: str, frame: dict) -> None:
        """Add a frame to a live mission."""
        ...

    def live_frames(self, mission: str, idle_s: float) -> AsyncIterator[dict]:
        """Frames of a live mission, until its end marker or `idle_s` of silence."""
        ...

    async def get(self, key: str) -> str | None:
        """Read a cached value."""
        ...

    async def put(self, key: str, value: str, ttl_s: int) -> None:
        """Cache a value for `ttl_s` seconds."""
        ...

    async def allow(self, key: str, per_minute: int) -> bool:
        """Count a use of `key` and say whether it is within the limit."""
        ...

    async def ping(self) -> bool:
        """Whether the bus is working."""
        ...

    async def close(self) -> None:
        """Release connections."""
        ...


class MemoryBus:
    """Everything in one process, lost when it stops."""

    def __init__(self) -> None:
        self.jobs: asyncio.Queue[str] = asyncio.Queue()
        self.listeners: dict[str, set[asyncio.Queue]] = defaultdict(set)
        self.live: dict[str, asyncio.Queue] = defaultdict(lambda: asyncio.Queue(maxsize=500))
        self.cache: dict[str, tuple[float, str]] = {}

    async def enqueue(self, mission: str) -> None:
        """Queue a mission for analysis."""
        await self.jobs.put(mission)

    async def work(self, handler: Handler) -> None:
        """Take queued missions one at a time, for ever."""
        while True:
            await handler(await self.jobs.get())

    async def publish(self, mission: str, message: dict) -> None:
        """Send an update to everyone watching a mission."""
        for queue in list(self.listeners.get(mission, ())):
            if queue.full():
                queue.get_nowait()  # a slow viewer loses old updates, never blocks analysis
            queue.put_nowait(message)

    @asynccontextmanager
    async def subscribe(self, mission: str) -> AsyncIterator[AsyncIterator[dict]]:
        """Receive a mission's updates while the context is open."""
        queue: asyncio.Queue = asyncio.Queue(maxsize=500)
        self.listeners[mission].add(queue)

        async def messages() -> AsyncIterator[dict]:
            while True:
                yield await queue.get()

        try:
            yield messages()
        finally:
            self.listeners[mission].discard(queue)

    async def push_frame(self, mission: str, frame: dict) -> None:
        """Add a frame to a live mission."""
        await self.live[mission].put(frame)

    async def live_frames(self, mission: str, idle_s: float) -> AsyncIterator[dict]:
        """Frames of a live mission, until its end marker or `idle_s` of silence."""
        try:
            while True:
                frame = await asyncio.wait_for(self.live[mission].get(), idle_s)
                if frame.get("end"):
                    return
                yield frame
        except TimeoutError:
            return
        finally:
            self.live.pop(mission, None)

    async def get(self, key: str) -> str | None:
        """Read a cached value."""
        expires, value = self.cache.get(key, (0, ""))
        return value if expires > time.monotonic() else None

    async def put(self, key: str, value: str, ttl_s: int) -> None:
        """Cache a value for `ttl_s` seconds."""
        now = time.monotonic()
        if len(self.cache) > 2000:
            self.cache = {k: v for k, v in self.cache.items() if v[0] > now}
        self.cache[key] = (now + ttl_s, value)

    async def allow(self, key: str, per_minute: int) -> bool:
        """Count a use of `key` and say whether it is within the limit."""
        bucket = f"rate:{key}:{int(time.time() // 60)}"
        used = int(await self.get(bucket) or 0) + 1
        await self.put(bucket, str(used), 60)
        return used <= per_minute

    async def ping(self) -> bool:
        """Whether the bus is working."""
        return True

    async def close(self) -> None:
        """Release connections."""
        return


class RedisBus:
    """Everything in Redis, shared between processes."""

    CLAIM_AFTER_MS = 60_000
    # How long one wait for work lasts. It must stay well under the socket's own limit, or an idle
    # worker looks to the client like a broken connection.
    WAIT_MS = 5_000
    SOCKET_LIMIT_S = 30

    def __init__(self, url: str) -> None:
        # Any, because the client's type hints cover text and bytes modes at once.
        self.r: Any = redis.from_url(url, decode_responses=True, health_check_interval=30,
                                      socket_timeout=self.SOCKET_LIMIT_S, socket_connect_timeout=5)
        self.consumer = f"{socket.gethostname()}-{uuid.uuid4().hex[:6]}"

    async def enqueue(self, mission: str) -> None:
        """Queue a mission for analysis."""
        await self.r.xadd(JOBS, {"mission": mission}, maxlen=10_000, approximate=True)

    async def work(self, handler: Handler) -> None:
        """Take missions one at a time, for ever. Outlives a restart of Redis."""
        while True:
            try:
                await self._take_jobs(handler)
            except (RedisConnectionError, RedisTimeoutError, ResponseError) as exc:
                log.warning("Lost Redis, trying again in 2 seconds", error=describe(exc))
                await asyncio.sleep(2)

    async def _take_jobs(self, handler: Handler) -> None:
        """Work through the queue. A mission whose worker died is claimed by another."""
        try:
            await self.r.xgroup_create(JOBS, GROUP, id="0", mkstream=True)
        except ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise
        while True:
            claimed = await self.r.xautoclaim(JOBS, GROUP, self.consumer, self.CLAIM_AFTER_MS, count=1)
            entries = claimed[1]
            if not entries:
                batch = await self.r.xreadgroup(GROUP, self.consumer, {JOBS: ">"}, count=1, block=self.WAIT_MS)
                entries = batch[0][1] if batch else []
            for entry, fields in entries:
                log.info("Job taken over from a stopped worker" if claimed[1] else "Job taken", mission=fields["mission"])
                beat = asyncio.create_task(self._heartbeat(entry))
                try:
                    await handler(fields["mission"])
                finally:
                    beat.cancel()
                await self.r.xack(JOBS, GROUP, entry)

    async def _heartbeat(self, entry: str) -> None:
        """Keep the job ours while it runs, so xautoclaim only sees jobs whose worker is gone."""
        while True:
            await asyncio.sleep(self.CLAIM_AFTER_MS / 4000)
            await self.r.xclaim(JOBS, GROUP, self.consumer, 0, [entry], justid=True)

    async def publish(self, mission: str, message: dict) -> None:
        """Send an update to everyone watching a mission."""
        await self.r.publish(f"sentinel:live:{mission}", json.dumps(message, default=str))

    @asynccontextmanager
    async def subscribe(self, mission: str) -> AsyncIterator[AsyncIterator[dict]]:
        """Receive a mission's updates while the context is open."""
        channel = self.r.pubsub(ignore_subscribe_messages=True)
        await channel.subscribe(f"sentinel:live:{mission}")

        async def messages() -> AsyncIterator[dict]:
            async for message in channel.listen():
                if message["type"] == "message":
                    yield json.loads(message["data"])

        try:
            yield messages()
        finally:
            await channel.aclose()

    async def push_frame(self, mission: str, frame: dict) -> None:
        """Add a frame to a live mission."""
        key = f"sentinel:ingest:{mission}"
        await self.r.xadd(key, {"frame": json.dumps(frame)}, maxlen=2000, approximate=True)
        await self.r.expire(key, 3600)

    async def live_frames(self, mission: str, idle_s: float) -> AsyncIterator[dict]:
        """Frames of a live mission, until its end marker or `idle_s` of silence."""
        key, last = f"sentinel:ingest:{mission}", "0"
        quiet_since = time.monotonic()
        while True:
            batch = await self.r.xread({key: last}, count=20, block=min(self.WAIT_MS, int(idle_s * 1000)))
            if not batch:
                if time.monotonic() - quiet_since >= idle_s:
                    return
                continue
            quiet_since = time.monotonic()
            for last, fields in batch[0][1]:  # noqa: B007 - `last` is where the next read starts
                frame = json.loads(fields["frame"])
                if frame.get("end"):
                    return
                yield frame

    async def get(self, key: str) -> str | None:
        """Read a cached value."""
        return await self.r.get(f"sentinel:cache:{key}")

    async def put(self, key: str, value: str, ttl_s: int) -> None:
        """Cache a value for `ttl_s` seconds."""
        await self.r.set(f"sentinel:cache:{key}", value, ex=ttl_s)

    async def allow(self, key: str, per_minute: int) -> bool:
        """Count a use of `key` and say whether it is within the limit."""
        bucket = f"sentinel:rate:{key}:{int(time.time() // 60)}"
        used = await self.r.incr(bucket)
        await self.r.expire(bucket, 60)
        return used <= per_minute

    async def ping(self) -> bool:
        """Whether the bus is working."""
        try:
            return bool(await self.r.ping())
        except redis.RedisError:
            return False

    async def close(self) -> None:
        """Release connections."""
        await self.r.aclose()


def make_bus(url: str) -> Bus:
    """Redis if an address is set, otherwise in memory."""
    return RedisBus(url) if url else MemoryBus()
