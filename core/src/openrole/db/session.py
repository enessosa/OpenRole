"""Engine, sessions and migrations for the SQLite file."""

from pathlib import Path

from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

MIGRATIONS = Path(__file__).parent / "migrations"


def make_engine(database_path: Path) -> Engine:
    """Engine for the SQLite file; foreign keys are enforced."""
    engine = create_engine(f"sqlite:///{database_path}")

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _record) -> None:
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    return engine


def migrate(engine: Engine) -> None:
    """Bring the database schema to the newest version (Alembic upgrade head)."""
    config = AlembicConfig()
    config.set_main_option("script_location", str(MIGRATIONS))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")


def open_database(database_path: Path) -> sessionmaker[Session]:
    """Create the parent folder, migrate and return a session factory."""
    database_path.parent.mkdir(parents=True, exist_ok=True)
    engine = make_engine(database_path)
    migrate(engine)
    return sessionmaker(engine, expire_on_commit=False)
