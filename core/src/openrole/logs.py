"""Logging to stdout only (docker logs); level from LOG_LEVEL, default INFO."""

import logging
import sys


class SkipHealthChecks(logging.Filter):
    """Drops uvicorn access log lines for GET /health (the Docker health check, once a minute)."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) >= 3:
            return args[2] != "/health"
        return True


def setup_logging(level: str = "INFO") -> None:
    logging.basicConfig(
        stream=sys.stdout,
        level=level.upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        force=True,
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    access = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, SkipHealthChecks) for f in access.filters):
        access.addFilter(SkipHealthChecks())
