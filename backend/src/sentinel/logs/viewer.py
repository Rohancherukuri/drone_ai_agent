"""`uv run sentinel-logs`: every service's log in one terminal."""

from __future__ import annotations

import argparse
import re
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from ..core.config import get_settings
from .reader import LEVELS, Entry, LogReader, Matcher

COLORS = {"debug": "\033[2m", "info": "", "warning": "\033[33m", "error": "\033[31m", "critical": "\033[1;31m"}


def ago(text: str) -> datetime:
    """Turn "15m", "2h" or "1d" into the moment that long ago."""
    m = re.fullmatch(r"(\d+)([smhd])", text)
    if not m:
        raise argparse.ArgumentTypeError("use a number and s, m, h or d, such as 15m")
    unit = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days"}[m[2]]
    return datetime.now(UTC) - timedelta(**{unit: int(m[1])})


def show(e: Entry, color: bool) -> str:
    """One line for a person: local time, service, level, message, then the fields."""
    fields = {k: v for k, v in e.fields.items() if k not in ("logger", "instance", "exception", "stack")}
    text = f"{e.ts.astimezone():%H:%M:%S} {e.service:<9} {e.level:<8} {e.message}"
    if fields:
        text += "  " + " ".join(f"{k}={v}" for k, v in fields.items())
    if trace := e.fields.get("exception") or e.fields.get("stack"):
        text += f"\n{trace}"
    return f"{COLORS[e.level]}{text}\033[0m" if color and COLORS[e.level] else text


def main(argv: list[str] | None = None) -> None:
    """Read the arguments and print matching lines."""
    settings = get_settings()
    p = argparse.ArgumentParser(prog="sentinel-logs", description="Show the logs of every service, merged by time.")
    p.add_argument("services", nargs="*", help="only these, such as: worker redis")
    p.add_argument("--level", choices=LEVELS, default="debug", help="this level and more serious ones")
    p.add_argument("--mission", default="", help="one mission's lines")
    p.add_argument("--request", default="", help="one web request, followed from the web server into the API")
    p.add_argument("--contains", default="", metavar="TEXT")
    p.add_argument("--since", type=ago, metavar="15m")
    p.add_argument("--lines", type=int, default=100)
    p.add_argument("--follow", "-f", action="store_true", help="keep showing new lines")
    p.add_argument("--json", action="store_true", help="one JSON object per line, for other tools")
    p.add_argument("--folder", type=Path, default=settings.log_dir, help="default: %(default)s")
    a = p.parse_args(argv)

    reader = LogReader(a.folder, settings.extra_logs())
    fields = {k: v for k, v in {"mission": a.mission, "request": a.request}.items() if v}
    color = sys.stdout.isatty() and not a.json
    if not reader.files():
        raise SystemExit(f"There are no logs in {a.folder}. Start the app first, or point --folder at the right place.")

    def write(entries: list[Entry]) -> None:
        for e in entries:
            print(e.model_dump_json() if a.json else show(e, color), flush=True)

    seen = reader.ends()
    write(reader.read(services=a.services, level=a.level, text=a.contains, since=a.since, limit=a.lines, **fields))
    keep = Matcher(set(a.services), a.level, a.contains, a.since, fields)
    try:
        while a.follow:
            time.sleep(0.5)
            write(reader.follow(keep, seen))
    except KeyboardInterrupt:
        pass
