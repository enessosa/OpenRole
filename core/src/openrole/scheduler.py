"""Starts a run every few hours (3 h ± jitter by default) in a background thread."""

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger

log = logging.getLogger(__name__)


def first_run_time(last_started: datetime | None, interval: timedelta, now: datetime) -> datetime:
    """Run now, unless the last run was less than one interval ago (fair use after restarts)."""
    if last_started is None:
        return now
    return max(now, last_started + interval)


def make_scheduler(
    job: Callable[[], object],
    *,
    interval_hours: float,
    jitter_minutes: float,
    last_started: datetime | None,
    now: datetime | None = None,
) -> BackgroundScheduler:
    """A scheduler (not started yet) that calls `job` every interval with random jitter."""
    interval = timedelta(hours=interval_hours)
    first = first_run_time(last_started, interval, now or datetime.now(UTC))

    def safe_job() -> None:
        try:
            job()
        except Exception:
            log.exception("run failed")

    scheduler = BackgroundScheduler(timezone=UTC)
    scheduler.add_job(
        safe_job,
        IntervalTrigger(hours=interval_hours, jitter=int(jitter_minutes * 60), timezone=UTC),
        id="run",
        next_run_time=first,
        max_instances=1,
        coalesce=True,
    )
    log.info("first run at %s, then every %s h", first.isoformat(), interval_hours)
    return scheduler
