from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from openrole.db.models import Company
from openrole.db.models import Job as JobRow
from openrole.detector import REAPPEAR_AFTER, apply_fetch
from openrole.models import Job

T0 = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)
T1 = T0 + timedelta(hours=3)
T2 = T0 + timedelta(hours=6)


def job(source_id: str, title: str = "Werkstudent") -> Job:
    return Job(source_id=source_id, title=title, url=f"https://acme.example/{source_id}")


def rows(session: Session) -> dict[str, JobRow]:
    return {row.source_id: row for row in session.scalars(select(JobRow))}


def setup(sessions: sessionmaker[Session]) -> Session:
    session = sessions()
    session.add(Company(id="acme", name="Acme"))
    session.commit()
    return session


def test_new_roles_are_inserted(sessions: sessionmaker[Session]) -> None:
    session = setup(sessions)
    changes = apply_fetch(session, "acme", [job("1"), job("2")], T0, remove_missing=True)
    assert changes.new == 2
    assert rows(session)["1"].first_seen == T0
    assert rows(session)["1"].appearance == 1


def test_same_roles_again_change_nothing_but_last_seen(sessions: sessionmaker[Session]) -> None:
    session = setup(sessions)
    apply_fetch(session, "acme", [job("1")], T0, remove_missing=True)
    changes = apply_fetch(session, "acme", [job("1", "New title")], T1, remove_missing=True)
    assert (changes.new, changes.still_open, changes.removed) == (0, 1, 0)
    row = rows(session)["1"]
    assert (row.first_seen, row.last_seen, row.title) == (T0, T1, "New title")


def test_missing_role_is_removed_after_successful_fetch(sessions: sessionmaker[Session]) -> None:
    session = setup(sessions)
    apply_fetch(session, "acme", [job("1"), job("2")], T0, remove_missing=True)
    changes = apply_fetch(session, "acme", [job("1")], T1, remove_missing=True)
    assert changes.removed == 1
    assert rows(session)["2"].removed_at == T1


def test_missing_role_is_kept_after_failed_fetch(sessions: sessionmaker[Session]) -> None:
    session = setup(sessions)
    apply_fetch(session, "acme", [job("1"), job("2")], T0, remove_missing=True)
    changes = apply_fetch(session, "acme", [], T1, remove_missing=False)
    assert changes.removed == 0
    assert rows(session)["2"].removed_at is None


def test_reappearing_role_gets_new_appearance(sessions: sessionmaker[Session]) -> None:
    session = setup(sessions)
    apply_fetch(session, "acme", [job("1")], T0, remove_missing=True)
    apply_fetch(session, "acme", [], T1, remove_missing=True)
    changes = apply_fetch(session, "acme", [job("1")], T1 + REAPPEAR_AFTER, remove_missing=True)
    assert changes.reappeared == 1
    row = rows(session)["1"]
    assert (row.removed_at, row.appearance) == (None, 2)


def test_role_missing_briefly_keeps_its_appearance(sessions: sessionmaker[Session]) -> None:
    # Unstable paging: a role drops out of one fetch and is back in the next.
    session = setup(sessions)
    apply_fetch(session, "acme", [job("1")], T0, remove_missing=True)
    apply_fetch(session, "acme", [], T1, remove_missing=True)
    assert rows(session)["1"].removed_at == T1
    changes = apply_fetch(session, "acme", [job("1")], T2, remove_missing=True)
    assert (changes.reappeared, changes.still_open) == (0, 1)
    row = rows(session)["1"]
    assert (row.removed_at, row.appearance, row.last_seen) == (None, 1, T2)


def test_gap_just_under_grace_period_is_not_reported(sessions: sessionmaker[Session]) -> None:
    session = setup(sessions)
    apply_fetch(session, "acme", [job("1")], T0, remove_missing=True)
    apply_fetch(session, "acme", [], T1, remove_missing=True)
    later = T1 + REAPPEAR_AFTER - timedelta(minutes=1)
    changes = apply_fetch(session, "acme", [job("1")], later, remove_missing=True)
    assert changes.reappeared == 0
    assert rows(session)["1"].appearance == 1


def test_duplicate_ids_in_one_fetch_are_stored_once(sessions: sessionmaker[Session]) -> None:
    session = setup(sessions)
    changes = apply_fetch(session, "acme", [job("1"), job("1")], T0, remove_missing=True)
    assert changes.new == 1
