from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from openrole.db.models import Base, Company, Job
from openrole.db.session import make_engine, migrate

NOW = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)


def test_migrations_match_models(tmp_path: Path) -> None:
    engine = make_engine(tmp_path / "test.db")
    migrate(engine)
    with engine.connect() as connection:
        context = MigrationContext.configure(connection, opts={"compare_type": False})
        assert compare_metadata(context, Base.metadata) == []


def test_migrate_twice_is_harmless(tmp_path: Path) -> None:
    engine = make_engine(tmp_path / "test.db")
    migrate(engine)
    migrate(engine)


def test_times_are_stored_and_returned_in_utc(sessions: sessionmaker[Session]) -> None:
    with sessions() as session:
        session.add(Company(id="acme", name="Acme"))
        session.add(
            Job(
                company_id="acme",
                source_id="1",
                url="https://acme.example/1",
                title="T",
                first_seen=NOW,
                last_seen=NOW,
                appearance=1,
            )
        )
        session.commit()
    with sessions() as session:
        job = session.scalars(select(Job)).one()
        assert job.first_seen == NOW
        assert job.first_seen.tzinfo is not None


def test_foreign_keys_are_enforced(sessions: sessionmaker[Session]) -> None:
    with sessions() as session, pytest.raises(IntegrityError):
        session.add(
            Job(
                company_id="unknown",
                source_id="1",
                url="u",
                title="T",
                first_seen=NOW,
                last_seen=NOW,
                appearance=1,
            )
        )
        session.commit()
