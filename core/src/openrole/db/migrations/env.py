"""Alembic environment: runs migrations on the connection passed in by openrole.db.session."""

from alembic import context
from sqlalchemy import create_engine

from openrole.db.models import Base

config = context.config
target_metadata = Base.metadata


def run(connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata, render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()


connection = config.attributes.get("connection")
if connection is not None:
    run(connection)
else:
    # Command line use (`uv run alembic ...` in core/): URL from alembic.ini.
    engine = create_engine(config.get_main_option("sqlalchemy.url", "sqlite:///openrole.db"))
    with engine.begin() as new_connection:
        run(new_connection)
