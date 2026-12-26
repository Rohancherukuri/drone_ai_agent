"""Writes this server's log in the same format as the drone analyst's services.

It uses only the standard library, because this project is separate from the analyst.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

ORDINARY = set(vars(logging.makeLogRecord({}))) | {"message", "asctime", "color_message", "taskName"}


class JsonLines(logging.Formatter):
    """One JSON object per line. Anything passed as `extra` becomes a field."""

    def format(self, record: logging.LogRecord) -> str:
        """Render one record."""
        line = {"ts": datetime.fromtimestamp(record.created, UTC).isoformat(), "level": record.levelname.lower(), "service": "airllm",
                "event": record.getMessage(), "logger": record.name, **{k: v for k, v in vars(record).items() if k not in ORDINARY}}
        if record.exc_info:
            line["exception"] = self.formatException(record.exc_info)
        return json.dumps(line, default=str, ensure_ascii=False)


def set_up(folder: str | None) -> None:
    """Log to the console, and to `airllm.jsonl` in `folder` when one is given."""
    console = logging.StreamHandler()
    console.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    handlers: list[logging.Handler] = [console]
    problem = None
    if folder:
        try:
            Path(folder).mkdir(parents=True, exist_ok=True)
            file = RotatingFileHandler(Path(folder) / "airllm.jsonl", maxBytes=10 << 20, backupCount=5, encoding="utf-8")
            file.setFormatter(JsonLines())
            handlers.append(file)
        except OSError as exc:
            problem = exc
    logging.basicConfig(level="INFO", handlers=handlers, force=True)
    if problem:
        logging.getLogger(__name__).warning("Logging to the console only: %s", problem)
