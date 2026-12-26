"""Writing, collecting and reading the logs of every service."""

from .writer import ServiceLogs, bound, get_logger, timed

__all__ = ["ServiceLogs", "bound", "get_logger", "timed"]
