"""Outbox: one row per user, role and appearance; guarantees every match is sent exactly once."""

import logging
import time
from collections.abc import Callable
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from openrole.config import Config
from openrole.db.models import Company, Job, OutboxEntry
from openrole.matcher import Matcher
from openrole.notifiers.base import Match, Notifier

log = logging.getLogger(__name__)


def open_jobs(session: Session, company_ids: list[str]) -> list[tuple[Job, Company]]:
    """Open roles of the given companies, newest first."""
    rows = session.execute(
        select(Job, Company)
        .join(Company, Job.company_id == Company.id)
        .where(Job.company_id.in_(company_ids), Job.removed_at.is_(None))
        .order_by(Job.first_seen.desc(), Job.id.desc())
    )
    return [(job, company) for job, company in rows]


def queue_matches(session: Session, config: Config, now: datetime) -> int:
    """Match all open roles against every user's filters and add missing outbox entries.

    All open roles are matched, not only new ones, so a changed filter also finds older roles;
    the unique key (user, job, appearance) keeps a role from being queued twice.
    """
    queued = 0
    for user in config.users:
        user_queued = 0
        matcher = Matcher.from_filters(user.filters)
        existing = {
            (job_id, appearance)
            for job_id, appearance in session.execute(
                select(OutboxEntry.job_id, OutboxEntry.appearance).where(
                    OutboxEntry.user_id == user.id
                )
            )
        }
        for job, _company in open_jobs(session, user.companies):
            if (job.id, job.appearance) in existing or not matcher.matches(job.title, job.location):
                continue
            session.add(
                OutboxEntry(
                    user_id=user.id,
                    job_id=job.id,
                    appearance=job.appearance,
                    created_at=now,
                    attempts=0,
                )
            )
            user_queued += 1
        log.info("%s: %d new match(es) queued", user.id, user_queued)
        queued += user_queued
    session.commit()
    return queued


def pending(session: Session, user_id: str) -> list[tuple[OutboxEntry, Job, Company]]:
    """Entries of a user that were not sent yet, oldest first, then in the order found."""
    rows = session.execute(
        select(OutboxEntry, Job, Company)
        .join(Job, OutboxEntry.job_id == Job.id)
        .join(Company, Job.company_id == Company.id)
        .where(OutboxEntry.user_id == user_id, OutboxEntry.sent_at.is_(None))
        .order_by(OutboxEntry.created_at, Job.id)
    )
    return [(entry, job, company) for entry, job, company in rows]


def deliver(
    session: Session,
    config: Config,
    notifier: Notifier,
    now: Callable[[], datetime],
    *,
    retry_seconds: float = 30,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Send all pending entries, one message per user; returns the number of users notified.

    A failed send is retried once after `retry_seconds`. If that fails too, the entries stay
    pending (attempts + 1 per try, last_error stored) and go out with the next run.
    """
    notified = 0
    for user in config.users:
        rows = pending(session, user.id)
        if not rows:
            continue
        matches = [Match(company.name, job.title, job.url) for _entry, job, company in rows]
        for attempt in (1, 2):
            try:
                notifier.send(user, matches)
            except Exception as error:
                log.error("%s: sending failed (attempt %d): %s", user.id, attempt, error)
                for entry, _job, _company in rows:
                    entry.attempts += 1
                    entry.last_error = f"{type(error).__name__}: {error}"
                session.commit()
                if attempt == 1:
                    sleep(retry_seconds)
                continue
            sent_at = now()
            for entry, _job, _company in rows:
                entry.sent_at = sent_at
            session.commit()
            notified += 1
            break
    return notified
