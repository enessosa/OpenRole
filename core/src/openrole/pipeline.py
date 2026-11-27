"""One run: sync config -> fetch every company once -> detect changes -> outbox -> notify."""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from openrole.adapters import fetch_company
from openrole.adapters.http import Fetcher, RobotsDisallowed
from openrole.config import Config, HtmlCompany, SitemapCompany
from openrole.db.models import Company, CompanyRun, Run, User, utcnow
from openrole.detector import Changes, apply_fetch
from openrole.models import FetchResult
from openrole.notifiers.base import Notifier
from openrole.outbox import deliver, queue_matches

log = logging.getLogger(__name__)

OK, SUSPICIOUS, ERROR = "ok", "suspicious", "error"


@dataclass(frozen=True)
class CompanyResult:
    """Outcome of fetching one company: status ok, suspicious or error."""

    status: str
    result: FetchResult | None = None
    changes: Changes = field(default_factory=Changes)
    error: str | None = None

    @property
    def roles_found(self) -> int:
        return len(self.result.jobs) if self.result else 0


def sync_config(session: Session, config: Config) -> None:
    """Upsert companies and users (ID + name); entries removed from the config stay."""
    for company in config.companies:
        session.merge(Company(id=company.id, name=company.name))
    for user in config.users:
        session.merge(User(id=user.id, name=user.name))
    session.commit()


def fetch_and_store(
    session: Session,
    company: HtmlCompany | SitemapCompany,
    fetcher: Fetcher,
    now: datetime,
    fetch: Callable[[HtmlCompany | SitemapCompany, Fetcher], FetchResult] = fetch_company,
) -> CompanyResult:
    """Fetch one company and store its roles with change detection.

    Errors never escape: they become status error. Zero roles or a probably truncated result
    become status suspicious; then roles are stored, but none is marked as removed.
    """
    try:
        result = fetch(company, fetcher)
    except RobotsDisallowed as error:
        log.error("%s: disallowed by robots.txt: %s", company.id, error)
        return CompanyResult(ERROR, error="disallowed by robots.txt")
    except Exception as error:
        log.exception("%s: fetch failed", company.id)
        first_line = str(error).splitlines()[0] if str(error) else ""
        return CompanyResult(ERROR, error=f"{type(error).__name__}: {first_line}")

    if not result.jobs:
        status, message = SUSPICIOUS, "no roles found (selectors may be broken)"
        log.warning("%s: %s", company.id, message)
    elif result.truncated:
        status, message = SUSPICIOUS, "possibly truncated"
        log.warning("%s: %d roles, %s", company.id, len(result.jobs), message)
    else:
        status, message = OK, None
    changes = apply_fetch(session, company.id, result.jobs, now, remove_missing=status == OK)
    session.commit()
    return CompanyResult(status, result, changes, message)


@dataclass(frozen=True)
class RunSummary:
    run_id: int
    companies: dict[str, CompanyResult]
    queued: int
    notified: int


def run_once(
    config: Config,
    sessions: sessionmaker[Session],
    fetcher: Fetcher,
    notifier: Notifier,
    *,
    now: Callable[[], datetime] = utcnow,
    retry_seconds: float = 30,
    sleep: Callable[[float], None] = time.sleep,
    fetch: Callable[[HtmlCompany | SitemapCompany, Fetcher], FetchResult] = fetch_company,
) -> RunSummary:
    """Fetch each company once (FR-09), queue matches for all open roles, then notify."""
    with sessions() as session:
        sync_config(session, config)
        run = Run(started_at=now())
        session.add(run)
        session.commit()
        log.info("run %d started", run.id)

        results = {}
        for company in config.companies:
            outcome = fetch_and_store(session, company, fetcher, now(), fetch)
            results[company.id] = outcome
            session.add(
                CompanyRun(
                    run_id=run.id,
                    company_id=company.id,
                    status=outcome.status,
                    roles_found=outcome.roles_found,
                    error=outcome.error,
                )
            )
            session.commit()

        queued = queue_matches(session, config, now())
        notified = deliver(session, config, notifier, now, retry_seconds=retry_seconds, sleep=sleep)
        run.finished_at = now()
        session.commit()
        log.info("run %d finished: %d queued, %d user(s) notified", run.id, queued, notified)
        return RunSummary(run.id, results, queued, notified)


def last_run_started(sessions: sessionmaker[Session]) -> datetime | None:
    with sessions() as session:
        return session.scalar(select(Run.started_at).order_by(Run.started_at.desc()).limit(1))
