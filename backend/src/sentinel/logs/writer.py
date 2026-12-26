"""How the Python services write logs, built on structlog.

Each service writes one JSON object per line to its own file in a shared folder, and a readable
version of the same line to the console. Libraries that use Python's standard logging go through the
same path, so nothing is lost.

    log = get_logger(__name__)
    with bound(mission="m1"):                      # added to every line written inside
        log.info("Frame analysed", frame=12)
        with timed(log, "Summary written"):        # adds how long it took, or logs the failure
            ...
"""

from __future__ import annotations

import logging
import os
import re
import socket
import sys
import time
from collections.abc import Iterator, MutableMapping
from contextlib import AbstractContextManager, contextmanager
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

import structlog

SENSITIVE = re.compile(r"(?i)(pass(word)?|secret|token|authorization|api_?key)$")
# Too chatty at INFO to be useful. Their warnings still come through.
QUIET = ("httpx", "httpcore", "jax", "camel", "openai", "langsmith", "websockets", "asyncio", "huggingface_hub", "fastembed",
         "uvicorn.access")  # the API logs its own requests, with an id and a duration


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    """A logger that takes fields: `log.info("Mission finished", frames=217)`."""
    return structlog.stdlib.get_logger(name)


def bound(**fields: Any) -> AbstractContextManager[None]:
    """Add fields to every line written inside the block, in this task and any task it starts."""
    return structlog.contextvars.bound_contextvars(**fields)


@contextmanager
def timed(log: structlog.stdlib.BoundLogger, message: str, level: int = logging.INFO, **fields: Any) -> Iterator[dict[str, Any]]:
    """Log `message` with its duration when the block ends, or a warning if it raises.

    The block may add fields to the dictionary it is given.
    """
    started = time.perf_counter()
    try:
        yield fields
    except Exception as exc:
        log.warning(f"{message}: failed", error=describe(exc), ms=round((time.perf_counter() - started) * 1000), **fields)
        raise
    log.log(level, message, ms=round((time.perf_counter() - started) * 1000), **fields)


def describe(exc: BaseException) -> str:
    """An exception on one line, with its type, because some have no message."""
    return f"{type(exc).__name__}: {exc}"[:500]


class ServiceLogs:
    """Sets up logging for one service.

    Args:
        service: Name shown on every line and used for the file, e.g. "api".
        folder: Where the file goes. None logs to the console only.
        level: Lowest level to keep.
        instance: Tells copies of a service apart. Each copy gets its own file, because two
            processes cannot safely rotate one file.
        secrets: Values to blank out wherever they appear, even inside an error message.
        max_mb: Size at which the file is rotated.
        keep: How many rotated files to keep.
    """

    def __init__(self, service: str, folder: Path | None, level: str = "INFO", instance: str | None = None,
                 secrets: tuple[str, ...] = (), max_mb: int = 10, keep: int = 5) -> None:
        self.service, self.folder, self.level, self.instance = service, folder, level.upper(), instance
        # Short values would blank out ordinary words.
        self.secrets = [s for s in secrets if len(s) >= 8]
        self.max_bytes, self.keep = max_mb << 20, keep

    @property
    def path(self) -> Path | None:
        """The file this service writes."""
        if self.folder is None:
            return None
        return self.folder / (f"{self.service}-{self.instance}.jsonl" if self.instance else f"{self.service}.jsonl")

    def start(self) -> None:
        """Begin logging. Calling it again replaces the earlier set-up."""
        shared: list[Any] = [
            structlog.contextvars.merge_contextvars,
            structlog.stdlib.add_logger_name,
            structlog.stdlib.add_log_level,
            structlog.stdlib.PositionalArgumentsFormatter(),
            structlog.stdlib.ExtraAdder(),
            structlog.processors.TimeStamper(fmt="iso", utc=True, key="ts"),
            self._identify,
            self._hide_fields,
        ]
        structlog.configure(processors=[*shared, structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
                            logger_factory=structlog.stdlib.LoggerFactory(), wrapper_class=structlog.stdlib.BoundLogger)

        root = logging.getLogger()
        for old in [h for h in root.handlers if getattr(h, "service_logs", False)]:
            root.removeHandler(old)
            old.close()
        console = logging.StreamHandler(sys.stderr)
        self._add(root, console, shared, structlog.dev.ConsoleRenderer(colors=sys.stderr.isatty(), timestamp_key="ts"))
        problem = self._add_file(root, shared)
        root.setLevel(self.level)
        for name in QUIET:
            logging.getLogger(name).setLevel(max(logging.WARNING, root.level))
        for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
            # uvicorn installs its own handlers. Send its lines through ours instead.
            logging.getLogger(name).handlers.clear()
            logging.getLogger(name).propagate = True
        logging.getLogger("uvicorn.error").setLevel(max(logging.INFO, root.level))  # debug prints every socket frame
        if problem:
            get_logger(__name__).warning("Logging to the console only", folder=str(self.folder), error=problem)

    def _add(self, root: logging.Logger, handler: logging.Handler, shared: list[Any], renderer: Any) -> None:
        """Attach a handler that renders our lines and other libraries' lines alike."""
        steps: list[Any] = [structlog.stdlib.ProcessorFormatter.remove_processors_meta]
        if isinstance(renderer, structlog.processors.JSONRenderer):
            steps.append(structlog.processors.format_exc_info)  # the console renderer does its own
        handler.setFormatter(Redacting(self.secrets, foreign_pre_chain=shared, processors=[*steps, renderer]))
        handler.service_logs = True  # type: ignore[attr-defined]  # marks it as ours, for start()
        root.addHandler(handler)

    def _add_file(self, root: logging.Logger, shared: list[Any]) -> str | None:
        """Attach the file handler. A folder that cannot be written must not stop the service."""
        if self.path is None:
            return None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            handler = RotatingFileHandler(self.path, maxBytes=self.max_bytes, backupCount=self.keep, encoding="utf-8")
        except OSError as exc:
            return describe(exc)
        self._add(root, handler, shared, structlog.processors.JSONRenderer(default=str, ensure_ascii=False))
        return None

    def _identify(self, _logger: Any, _method: str, line: MutableMapping[str, Any]) -> MutableMapping[str, Any]:
        """Say which service wrote the line, unless the line already does."""
        line.setdefault("service", self.service)
        if self.instance:
            line.setdefault("instance", self.instance)
        return line

    @staticmethod
    def _hide_fields(_logger: Any, _method: str, line: MutableMapping[str, Any]) -> MutableMapping[str, Any]:
        """Blank out fields whose name says they are secret, and drop uvicorn's coloured duplicate."""
        line.pop("color_message", None)
        for key in line:
            if SENSITIVE.search(key):
                line[key] = "[hidden]"
        return line


class Redacting(structlog.stdlib.ProcessorFormatter):
    """Removes known secrets from the finished line, wherever they ended up."""

    def __init__(self, secrets: list[str], **options: Any) -> None:
        super().__init__(**options)
        self.secrets = secrets

    def format(self, record: logging.LogRecord) -> str:
        """Render the record, then blank out any secret in it."""
        text = super().format(record)
        for secret in self.secrets:
            text = text.replace(secret, "[hidden]")
        return text


def host_name() -> str:
    """This machine or container, for telling workers apart."""
    return re.sub(r"[^A-Za-z0-9]", "", os.environ.get("HOSTNAME") or socket.gethostname())[:12] or "local"
