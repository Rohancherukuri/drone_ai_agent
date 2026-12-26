"""Reads every service's log as one timeline.

Our own services and the web server write JSON. Redis, SurrealDB and Ollama have formats of their
own, so each line is recognised by its shape. A line nobody recognises is still shown, with the time
of the line before it.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel

LEVELS = ("debug", "info", "warning", "error", "critical")
TAIL_BYTES = 4 << 20  # how far back to look in each file
ALIASES = {"trace": "debug", "notice": "info", "warn": "warning", "err": "error", "crit": "critical", "alert": "critical",
           "emerg": "critical", "fatal": "critical", "exception": "error"}
REDIS_LEVELS = {".": "debug", "-": "info", "*": "info", "#": "warning"}
TROUBLE = re.compile(r"(?i)warning|error|fail|can.t|unable|denied|refused")


class Entry(BaseModel):
    """One log line, whoever wrote it."""

    ts: datetime
    level: str = "info"
    service: str
    message: str
    fields: dict[str, Any] = {}


def _level(name: object) -> str:
    """One of LEVELS, whatever the service calls it."""
    text = str(name or "info").lower()
    text = ALIASES.get(text, text)
    return text if text in LEVELS else "info"


def _moment(text: str) -> datetime:
    """Parse an ISO time. Nanoseconds are cut to what Python can hold, and no zone means UTC."""
    ts = datetime.fromisoformat(re.sub(r"(\.\d{6})\d+", r"\1", text))
    return ts if ts.tzinfo else ts.replace(tzinfo=UTC)


def _json(line: str, service: str) -> Entry | None:
    """Our services, the web server, and SurrealDB in JSON mode."""
    if not line.startswith("{"):
        return None
    data = json.loads(line)
    ts = data.pop("ts", None) or data.pop("timestamp", None)
    level = data.pop("level", None)
    nested = data.pop("fields", None)
    if isinstance(nested, dict):  # SurrealDB puts the message one level down
        data |= nested
    message = data.pop("event", None) or data.pop("message", None) or ""
    return Entry(ts=_moment(ts), level=_level(level), service=str(data.pop("service", service)), message=str(message),
                 fields={k: v for k, v in data.items() if v not in (None, "", "-")})


def _redis(line: str, service: str) -> Entry | None:
    """`1:M 25 Dec 2026 12:00:00.123 * Ready to accept connections`."""
    m = re.match(r"\d+:\w (\d{1,2} \w{3} \d{4} [\d:]{8}\.\d{3}) ([.\-*#]) (.*)", line)
    if not m:
        return None
    # Redis marks ordinary start-up lines "#" too, so the words decide.
    level = "info" if m[2] == "#" and not TROUBLE.search(m[3]) else REDIS_LEVELS[m[2]]
    return Entry(ts=datetime.strptime(m[1], "%d %b %Y %H:%M:%S.%f"), level=level, service=service, message=m[3])


def _nginx(line: str, service: str) -> Entry | None:
    """`2026/12/25 12:00:00 [error] 7#7: *1 upstream timed out`."""
    m = re.match(r"(\d{4}/\d\d/\d\d [\d:]{8}) \[(\w+)\] \d+#\d+: (.*)", line)
    if not m:
        return None
    return Entry(ts=datetime.strptime(m[1], "%Y/%m/%d %H:%M:%S"), level=_level(m[2]), service=service, message=m[3])


def _ollama(line: str, service: str) -> Entry | None:
    """`time=2026-12-25T12:00:00Z level=INFO source=x.go:1 msg="loaded"` and its request lines."""
    if line.startswith("time="):
        pairs = {k: json.loads(v) if v.startswith('"') else v for k, v in re.findall(r'(\w[\w.]*)=("(?:[^"\\]|\\.)*"|\S*)', line)}
        return Entry(ts=_moment(pairs.pop("time")), level=_level(pairs.pop("level", "info")), service=service,
                     message=pairs.pop("msg", ""), fields={k: v for k, v in pairs.items() if v})
    m = re.match(r'\[GIN\] (\d{4}/\d\d/\d\d) - ([\d:]{8}) \| +(\d{3}) \| +(\S+) \| +\S+ \| (\w+) +"([^"]+)"', line)
    if not m:
        return None
    ts = datetime.strptime(f"{m[1]} {m[2]}", "%Y/%m/%d %H:%M:%S")
    status = int(m[3])
    return Entry(ts=ts, level="error" if status >= 500 else "warning" if status >= 400 else "info", service=service,
                 message="Request", fields={"method": m[5], "path": m[6], "status": status, "took": m[4]})


def _surreal(line: str, service: str) -> Entry | None:
    """`2026-12-25T12:00:00.123456Z  INFO surreal::net: Started web server`."""
    m = re.match(r"(\d{4}-\d\d-\d\dT\S+Z)\s+(\w+)\s+(?:(\S+?):\s)?(.*)", line)
    return Entry(ts=_moment(m[1]), level=_level(m[2]), service=service, message=m[4], fields={"logger": m[3]} if m[3] else {}) if m else None


PARSERS: tuple[Callable[[str, str], Entry | None], ...] = (_json, _redis, _nginx, _ollama, _surreal)


def parse(line: str, service: str, previous: datetime | None = None) -> Entry | None:
    """Read one line. Blank lines, and unreadable ones with no neighbour to date them by, give None.

    The time has no zone if the service left it out. `settle` works it out from the file.
    """
    line = re.sub(r"\x1b\[[\d;]*m", "", line).rstrip()
    if not line.strip():
        return None
    for parser in PARSERS:
        try:
            if entry := parser(line, service):
                return entry
        except (ValueError, KeyError, TypeError):
            continue
    return Entry(ts=previous, service=service, message=line) if previous else None


def settle(entries: list[Entry], modified: float) -> list[Entry]:
    """Give a zone to times that were written without one.

    Redis, nginx and some of Ollama's lines use local time and do not say whose. A container is
    usually on UTC while the computer reading its files is not. The last line was written when the
    file was last modified, so the difference between the two is the zone.
    """
    bare = [e for e in entries if e.ts.tzinfo is None]
    if bare:
        gap = (datetime.fromtimestamp(modified, UTC) - bare[-1].ts.replace(tzinfo=UTC)).total_seconds()
        quarter = 900  # every time zone is a multiple of fifteen minutes from UTC
        zone = timezone(timedelta(seconds=max(-14, min(14, -round(gap / quarter) * quarter / 3600)) * 3600))
        for e in bare:
            e.ts = e.ts.replace(tzinfo=zone).astimezone(UTC)
    return entries


class LogReader:
    """Finds and merges the log files in a folder.

    Args:
        folder: The shared log folder.
        extra: Files kept elsewhere, by service, such as Ollama's own log on Windows.
    """

    def __init__(self, folder: Path | None, extra: dict[str, Path] | None = None) -> None:
        self.folder, self.extra = folder, extra or {}

    def files(self) -> dict[Path, str]:
        """Every log file with the service it belongs to. `worker-ab12.jsonl.1` belongs to worker."""
        found: dict[Path, str] = {}
        if self.folder and self.folder.is_dir():
            for path in sorted(self.folder.iterdir()):
                if path.is_file() and re.search(r"\.(jsonl|log)(\.|$)", path.name) and (m := re.match(r"[a-z]+", path.name)):
                    found[path] = m[0]
        found |= {path: service for service, path in self.extra.items() if path.is_file()}
        return found

    def services(self) -> list[str]:
        """Services that have written something."""
        return sorted(set(self.files().values()))

    @staticmethod
    def _tail(path: Path, service: str) -> list[Entry]:
        """The last few megabytes of a file."""
        try:
            with path.open("rb") as f:
                size = f.seek(0, 2)
                f.seek(max(0, size - TAIL_BYTES))
                text = f.read().decode("utf-8", "replace")
            modified = path.stat().st_mtime
        except OSError:
            return []  # rotated away or not ours to read
        lines = text.splitlines()
        previous = None
        entries: list[Entry] = []
        for line in lines[1:] if size > TAIL_BYTES else lines:  # the first may be cut in half
            if entry := parse(line, service, previous):
                previous = entry.ts
                entries.append(entry)
        return settle(entries, modified)

    def read(self, *, services: Iterable[str] = (), level: str = "debug", text: str = "", since: datetime | None = None,
             limit: int = 200, **fields: str) -> list[Entry]:
        """The newest matching lines, oldest first.

        Args:
            services: Only these. Empty means all.
            level: This level and more serious ones.
            text: Must appear in the message or a field, in any case.
            since: Not before this moment.
            limit: How many lines to return.
            fields: Exact matches, such as `mission="m1"` or `request="ab12"`.
        """
        # A file can hold another service's lines: browser errors arrive through the API.
        keep = Matcher(set(services), level, text, since, {k: v for k, v in fields.items() if v})
        found = [e for path, name in self.files().items() for e in self._tail(path, name) if keep(e)]
        found.sort(key=lambda e: e.ts)
        return found[-limit:]

    def follow(self, keep: Matcher, seen: dict[Path, int]) -> list[Entry]:
        """Lines added since the last call. `seen` holds how far each file has been read."""
        fresh: list[Entry] = []
        for path, service in self.files().items():
            try:
                stat = path.stat()
                size = stat.st_size
                start = seen.get(path, 0)
                if size < start:
                    start = 0  # the file was rotated or emptied
                if size == start:
                    continue
                with path.open("rb") as f:
                    f.seek(start)
                    chunk = f.read()
            except OSError:
                continue
            whole = chunk[: chunk.rfind(b"\n") + 1]  # leave a half-written line for next time
            seen[path] = start + len(whole)
            previous = datetime.now(UTC)
            new = [e for line in whole.decode("utf-8", "replace").splitlines() if (e := parse(line, service, previous))]
            fresh += filter(keep, settle(new, stat.st_mtime))
        return sorted(fresh, key=lambda e: e.ts)

    def ends(self) -> dict[Path, int]:
        """The current end of every file, as a starting point for `follow`."""
        return {path: path.stat().st_size for path in self.files()}


class Matcher:
    """Decides whether a line is wanted."""

    def __init__(self, services: set[str], level: str = "debug", text: str = "", since: datetime | None = None, fields: dict[str, str] | None = None) -> None:
        self.services, self.floor, self.text, self.since, self.fields = services, LEVELS.index(_level(level)), text.lower(), since, fields or {}

    def __call__(self, e: Entry) -> bool:
        """Whether the line passes every filter."""
        return ((not self.services or e.service in self.services) and LEVELS.index(e.level) >= self.floor
                and (self.since is None or e.ts >= self.since)
                and all(str(e.fields.get(k)) == v for k, v in self.fields.items())
                and (not self.text or self.text in f"{e.message} {json.dumps(e.fields, default=str, ensure_ascii=False)}".lower()))
