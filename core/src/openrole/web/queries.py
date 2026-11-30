"""Read-only queries behind the dashboard pages."""

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import InstrumentedAttribute, Session

from openrole.config import Config, User
from openrole.db.models import Company, CompanyRun, Job, OutboxEntry, Run
from openrole.matcher import Matcher, normalize

TITLE_WORD = re.compile(r"[^\W\d_]+(?:[+#]+|\d+)?")
TITLE_QUALIFIER = re.compile(r"\(\s*(?:[mfwxd](?:[\s/._-]*[mfwxd]){1,3}|all genders)\s*\)")
TITLE_STOP_WORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "as",
        "at",
        "auf",
        "aus",
        "bei",
        "das",
        "de",
        "der",
        "des",
        "die",
        "ein",
        "eine",
        "for",
        "fuer",
        "im",
        "in",
        "mit",
        "of",
        "on",
        "or",
        "the",
        "to",
        "und",
        "von",
        "with",
        "zu",
        "zum",
        "zur",
    ]
)
TOP_WORDS = 15


@dataclass(frozen=True)
class CompanyStatus:
    id: str
    name: str
    last_run: datetime | None
    status: str | None
    roles_found: int | None
    error: str | None
    open_roles: int
    followers: list[str]


@dataclass(frozen=True)
class PendingStatus:
    user_id: str
    user: str
    count: int
    attempts: int
    last_error: str | None
    last_sent: datetime | None


@dataclass(frozen=True)
class RunRow:
    id: int
    started_at: datetime
    finished_at: datetime | None
    statuses: Counter[str]
    roles_found: int
    new_roles: int
    removed_roles: int


@dataclass(frozen=True)
class RunCompany:
    company_id: str
    name: str
    status: str
    roles_found: int
    error: str | None


@dataclass(frozen=True)
class ResultRow:
    job: Job
    company: str
    users: list[User] = field(default_factory=list)


@dataclass(frozen=True)
class JobAnalytics:
    total: int
    matched: int
    all_words: list[tuple[str, int]]
    matched_words: list[tuple[str, int]]


def title_words(title: str) -> set[str]:
    """Count each normalized word at most once per title."""
    text = TITLE_QUALIFIER.sub(" ", normalize(title))
    return {
        word for word in TITLE_WORD.findall(text) if len(word) >= 2 and word not in TITLE_STOP_WORDS
    }


def job_analytics(rows: list[ResultRow], user_id: str) -> JobAnalytics:
    all_words: Counter[str] = Counter()
    matched_words: Counter[str] = Counter()
    matched = 0
    for row in rows:
        words = title_words(row.job.title)
        all_words.update(words)
        if any(not user_id or user.id == user_id for user in row.users):
            matched += 1
            matched_words.update(words)

    def ranking(counts: Counter[str]) -> list[tuple[str, int]]:
        return sorted(counts.items(), key=lambda entry: (-entry[1], entry[0]))[:TOP_WORDS]

    return JobAnalytics(len(rows), matched, ranking(all_words), ranking(matched_words))


def matchers(config: Config) -> list[tuple[User, Matcher]]:
    return [(user, Matcher.from_filters(user.filters)) for user in config.users]


def matching_users(job: Job, users: list[tuple[User, Matcher]]) -> list[User]:
    """Users who follow the job's company and whose filters match it."""
    return [
        user
        for user, matcher in users
        if job.company_id in user.companies and matcher.matches(job.title, job.location)
    ]


def company_statuses(session: Session, config: Config) -> list[CompanyStatus]:
    open_counts: dict[str, int] = {
        company_id: count
        for company_id, count in session.execute(
            select(Job.company_id, func.count())
            .where(Job.removed_at.is_(None))
            .group_by(Job.company_id)
        )
    }
    statuses = []
    for company in config.companies:
        last = session.execute(
            select(Run.started_at, CompanyRun)
            .join(Run, CompanyRun.run_id == Run.id)
            .where(CompanyRun.company_id == company.id)
            .order_by(Run.started_at.desc())
            .limit(1)
        ).first()
        started, company_run = last if last else (None, None)
        statuses.append(
            CompanyStatus(
                id=company.id,
                name=company.name,
                last_run=started,
                status=company_run.status if company_run else None,
                roles_found=company_run.roles_found if company_run else None,
                error=company_run.error if company_run else None,
                open_roles=open_counts.get(company.id, 0),
                followers=[u.name for u in config.users if company.id in u.companies],
            )
        )
    return statuses


def pending_statuses(session: Session, config: Config) -> list[PendingStatus]:
    statuses = []
    for user in config.users:
        entries = session.scalars(
            select(OutboxEntry)
            .where(OutboxEntry.user_id == user.id, OutboxEntry.sent_at.is_(None))
            .order_by(OutboxEntry.id.desc())
        ).all()
        last_sent = session.scalar(
            select(func.max(OutboxEntry.sent_at)).where(OutboxEntry.user_id == user.id)
        )
        statuses.append(
            PendingStatus(
                user_id=user.id,
                user=user.name,
                count=len(entries),
                attempts=max((e.attempts for e in entries), default=0),
                last_error=next((e.last_error for e in entries if e.last_error), None),
                last_sent=last_sent,
            )
        )
    return statuses


def count_runs(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(Run)) or 0


def run_rows(session: Session, *, limit: int, offset: int = 0) -> list[RunRow]:
    """Runs, newest first, with status counts and the roles that appeared or vanished in them."""
    runs = session.scalars(
        select(Run).order_by(Run.started_at.desc(), Run.id.desc()).limit(limit).offset(offset)
    ).all()
    return [run_row(session, run) for run in runs]


def run_row(session: Session, run: Run) -> RunRow:
    company_runs = session.scalars(select(CompanyRun).where(CompanyRun.run_id == run.id)).all()
    new_roles = removed_roles = 0
    if run.finished_at is not None:
        new_roles = count_jobs_between(session, Job.first_seen, run.started_at, run.finished_at)
        removed_roles = count_jobs_between(session, Job.removed_at, run.started_at, run.finished_at)
    return RunRow(
        id=run.id,
        started_at=run.started_at,
        finished_at=run.finished_at,
        statuses=Counter(cr.status for cr in company_runs),
        roles_found=sum(cr.roles_found for cr in company_runs),
        new_roles=new_roles,
        removed_roles=removed_roles,
    )


def count_jobs_between(
    session: Session, column: InstrumentedAttribute[Any], start: datetime, end: datetime
) -> int:
    return (
        session.scalar(select(func.count()).select_from(Job).where(column >= start, column <= end))
        or 0
    )


def run_companies(session: Session, run_id: int) -> list[RunCompany]:
    rows = session.execute(
        select(CompanyRun, Company)
        .join(Company, CompanyRun.company_id == Company.id)
        .where(CompanyRun.run_id == run_id)
        .order_by(Company.name)
    )
    return [
        RunCompany(cr.company_id, company.name, cr.status, cr.roles_found, cr.error)
        for cr, company in rows
    ]


def jobs_between(
    session: Session, column: InstrumentedAttribute[Any], start: datetime, end: datetime
) -> list[tuple[Job, str]]:
    rows = session.execute(
        select(Job, Company.name)
        .join(Company, Job.company_id == Company.id)
        .where(column >= start, column <= end)
        .order_by(Company.name, Job.title)
    )
    return list(rows)


@dataclass(frozen=True)
class ResultQuery:
    """Filters of the results page; empty values do not restrict."""

    q: str = ""
    company: str = ""
    user: str = ""
    state: str = "open"  # open, removed or all
    since_days: int | None = None


def results(session: Session, config: Config, query: ResultQuery, now: datetime) -> list[ResultRow]:
    """All stored roles that pass the query, newest first, with the users they match."""
    statement = select(Job, Company.name).join(Company, Job.company_id == Company.id)
    if query.state == "open":
        statement = statement.where(Job.removed_at.is_(None))
    elif query.state == "removed":
        statement = statement.where(Job.removed_at.is_not(None))
    if query.company:
        statement = statement.where(Job.company_id == query.company)
    if query.since_days:
        statement = statement.where(Job.first_seen >= now - timedelta(days=query.since_days))
    statement = statement.order_by(Job.first_seen.desc(), Job.id.desc())

    users = matchers(config)
    words = normalize(query.q).split()
    rows = []
    for job, company in session.execute(statement):
        if words:
            text = normalize(f"{job.title} {job.location or ''} {company}")
            if not all(word in text for word in words):
                continue
        matched = matching_users(job, users)
        if query.user and query.user not in {u.id for u in matched}:
            continue
        rows.append(ResultRow(job, company, matched))
    return rows


def preview_matches(session: Session, user: User, limit: int = 8) -> tuple[int, list[ResultRow]]:
    """How many open roles a (possibly unsaved) user would get, plus the newest few."""
    matcher = Matcher.from_filters(user.filters)
    rows = session.execute(
        select(Job, Company.name)
        .join(Company, Job.company_id == Company.id)
        .where(Job.company_id.in_(user.companies), Job.removed_at.is_(None))
        .order_by(Job.first_seen.desc(), Job.id.desc())
    )
    matched = [
        ResultRow(job, company) for job, company in rows if matcher.matches(job.title, job.location)
    ]
    return len(matched), matched[:limit]
