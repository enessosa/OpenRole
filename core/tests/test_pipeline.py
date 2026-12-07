"""One run end to end against a temporary SQLite file; HTTP is mocked."""

from datetime import UTC, datetime, timedelta

import httpx
import respx
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from openrole.adapters.http import Fetcher, RobotsDisallowed, make_client
from openrole.config import Config, HtmlCompany, SitemapCompany
from openrole.db.models import CompanyRun, Job, OutboxEntry
from openrole.models import FetchResult
from openrole.models import Job as Role
from openrole.notifiers.base import Match
from openrole.pipeline import run_once

from .conftest import make_config


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, hours: float = 3) -> None:
        self.now += timedelta(hours=hours)


class FakeNotifier:
    def __init__(self, failures: int = 0) -> None:
        self.failures = failures
        self.sent: list[tuple[str, list[Match]]] = []

    def send(self, user: object, matches: list[Match]) -> None:
        if self.failures:
            self.failures -= 1
            raise ConnectionError("SMTP down")
        self.sent.append((user.id, matches))  # type: ignore[attr-defined]


def role(source_id: str, title: str = "Werkstudent", location: str | None = "München") -> Role:
    return Role(
        source_id=source_id, title=title, url=f"https://x.example/{source_id}", location=location
    )


class Sources:
    """Fake fetch: roles per company; an exception instead of a list fails that company."""

    def __init__(self, **roles: list[Role] | Exception) -> None:
        self.roles = roles
        self.calls: list[str] = []

    def __call__(self, company: HtmlCompany | SitemapCompany, _fetcher: Fetcher) -> FetchResult:
        self.calls.append(company.id)
        roles = self.roles.get(company.id, [])
        if isinstance(roles, Exception):
            raise roles
        return FetchResult(jobs=roles)


def run(
    config: Config,
    sessions: sessionmaker[Session],
    sources: Sources,
    notifier: FakeNotifier,
    clock: Clock,
    sleeps: list[float] | None = None,
) -> None:
    with make_client() as client:
        run_once(
            config,
            sessions,
            Fetcher(client),
            notifier,
            now=clock,
            fetch=sources,
            sleep=(sleeps if sleeps is not None else []).append,
        )


def titles(notifier: FakeNotifier, user_id: str) -> list[list[str]]:
    return [[m.title for m in matches] for uid, matches in notifier.sent if uid == user_id]


def test_first_run_sends_one_email_per_user_with_all_matches(
    sessions: sessionmaker[Session],
) -> None:
    sources = Sources(
        acme=[role("1", "Werkstudent A"), role("2", "Praktikant")],
        globex=[role("3", "Werkstudent B"), role("4", "Werkstudent C", "Berlin")],
    )
    notifier = FakeNotifier()
    run(make_config(), sessions, sources, notifier, Clock())
    assert titles(notifier, "a") == [["Werkstudent A", "Werkstudent B"]]
    assert titles(notifier, "b") == [["Werkstudent B", "Werkstudent C"]]


def test_each_company_is_fetched_once_per_run(sessions: sessionmaker[Session]) -> None:
    sources = Sources()
    run(make_config(), sessions, sources, FakeNotifier(), Clock())
    assert sources.calls == ["acme", "globex"]


def test_nothing_is_sent_twice(sessions: sessionmaker[Session]) -> None:
    sources = Sources(acme=[role("1")])
    notifier, clock = FakeNotifier(), Clock()
    run(make_config(), sessions, sources, notifier, clock)
    clock.advance()
    run(make_config(), sessions, sources, notifier, clock)
    assert len(notifier.sent) == 1


def test_no_email_without_matches(sessions: sessionmaker[Session]) -> None:
    notifier = FakeNotifier()
    run(make_config(), sessions, Sources(acme=[role("1", "Praktikant")]), notifier, Clock())
    assert notifier.sent == []


def test_only_roles_of_followed_companies(sessions: sessionmaker[Session]) -> None:
    notifier = FakeNotifier()
    run(make_config(), sessions, Sources(acme=[role("1")]), notifier, Clock())
    assert titles(notifier, "b") == []


def test_reappearing_role_is_sent_again(sessions: sessionmaker[Session]) -> None:
    notifier, clock = FakeNotifier(), Clock()
    run(make_config(), sessions, Sources(acme=[role("1"), role("2")]), notifier, clock)
    clock.advance()
    run(make_config(), sessions, Sources(acme=[role("2")]), notifier, clock)
    clock.advance(hours=72)
    run(make_config(), sessions, Sources(acme=[role("1"), role("2")]), notifier, clock)
    assert titles(notifier, "a") == [["Werkstudent", "Werkstudent"], ["Werkstudent"]]


def test_role_missing_from_one_run_is_not_sent_again(sessions: sessionmaker[Session]) -> None:
    # Unstable paging (seen with PwC): a role is missing from one run and back in the next.
    notifier, clock = FakeNotifier(), Clock()
    run(make_config(), sessions, Sources(acme=[role("1"), role("2")]), notifier, clock)
    clock.advance()
    run(make_config(), sessions, Sources(acme=[role("2")]), notifier, clock)
    clock.advance()
    run(make_config(), sessions, Sources(acme=[role("1"), role("2")]), notifier, clock)
    assert titles(notifier, "a") == [["Werkstudent", "Werkstudent"]]


def test_failed_company_removes_nothing_and_others_continue(
    sessions: sessionmaker[Session],
) -> None:
    notifier, clock = FakeNotifier(), Clock()
    run(make_config(), sessions, Sources(acme=[role("1")]), notifier, clock)
    clock.advance()
    sources = Sources(acme=httpx.ConnectError("down"), globex=[role("9")])
    run(make_config(), sessions, sources, notifier, clock)
    with sessions() as session:
        assert session.scalars(select(Job.removed_at)).all() == [None, None]
        statuses = session.execute(
            select(CompanyRun.company_id, CompanyRun.status, CompanyRun.error).where(
                CompanyRun.run_id == 2
            )
        ).all()
    assert statuses[0][:2] == ("acme", "error")
    assert "ConnectError" in statuses[0][2]
    assert statuses[1][:2] == ("globex", "ok")


def test_zero_roles_is_suspicious_and_removes_nothing(sessions: sessionmaker[Session]) -> None:
    clock = Clock()
    run(make_config(), sessions, Sources(acme=[role("1")]), FakeNotifier(), clock)
    clock.advance()
    run(make_config(), sessions, Sources(acme=[]), FakeNotifier(), clock)
    with sessions() as session:
        assert session.scalar(select(Job.removed_at)) is None
        status = session.scalar(
            select(CompanyRun.status).where(CompanyRun.run_id == 2, CompanyRun.company_id == "acme")
        )
    assert status == "suspicious"


def test_robots_block_is_an_error(sessions: sessionmaker[Session]) -> None:
    sources = Sources(acme=RobotsDisallowed("https://acme.example/jobs"))
    run(make_config(), sessions, sources, FakeNotifier(), Clock())
    with sessions() as session:
        error = session.scalar(select(CompanyRun.error).where(CompanyRun.company_id == "acme"))
    assert error == "disallowed by robots.txt"


def test_failed_send_is_retried_once_then_sent_with_next_run(
    sessions: sessionmaker[Session],
) -> None:
    notifier, clock, sleeps = FakeNotifier(failures=2), Clock(), []
    run(make_config(), sessions, Sources(acme=[role("1")]), notifier, clock, sleeps)
    assert notifier.sent == []
    assert sleeps == [30]
    with sessions() as session:
        entry = session.scalars(select(OutboxEntry)).one()
        assert (entry.sent_at, entry.attempts) == (None, 2)
        assert "SMTP down" in (entry.last_error or "")
    clock.advance()
    run(make_config(), sessions, Sources(acme=[role("1"), role("2")]), notifier, clock)
    assert titles(notifier, "a") == [["Werkstudent", "Werkstudent"]]


def test_filter_change_finds_older_roles(sessions: sessionmaker[Session]) -> None:
    notifier, clock = FakeNotifier(), Clock()
    sources = Sources(globex=[role("1", "Werkstudent"), role("2", "Praktikant")])
    run(make_config(), sessions, sources, notifier, clock)
    config = make_config()
    users = [u.model_dump() for u in config.users]
    users[1]["filters"] = {"title_any": ["Werkstudent", "Praktikant"]}
    clock.advance()
    run(make_config(users=users), sessions, sources, notifier, clock)
    assert titles(notifier, "b") == [["Werkstudent"], ["Praktikant"]]


@respx.mock
def test_shared_company_is_requested_once(sessions: sessionmaker[Session]) -> None:
    """FR-09 with real adapters: HTTP requests counted."""
    respx.get("https://acme.example/robots.txt").mock(return_value=httpx.Response(404))
    respx.get("https://globex.example/robots.txt").mock(return_value=httpx.Response(404))
    respx.get("https://acme.example/jobs").mock(return_value=httpx.Response(200, text=""))
    globex = respx.get("https://globex.example/jobs").mock(
        return_value=httpx.Response(
            200, text='<li id="7" data-url="https://globex.example/7">Werkstudent</li>'
        )
    )
    notifier = FakeNotifier()
    with make_client() as client:
        run_once(make_config(), sessions, Fetcher(client), notifier, sleep=lambda _s: None)
    assert globex.call_count == 1
    assert titles(notifier, "b") == [["Werkstudent"]]
