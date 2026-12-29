"""Alembic environment: the app's metadata and database, online mode only."""

from alembic import context
from sqlalchemy import Connection

from app import models  # noqa: F401  (registers the tables)
from app.config import get_settings
from app.db import Base, build_engine
from app.migrations import include_object

config = context.config


def run(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=Base.metadata,
        # SQLite can't alter a column in place: batch mode copies the table instead.
        render_as_batch=connection.dialect.name == "sqlite",
        compare_type=True,
        include_object=include_object,
    )
    with context.begin_transaction():
        context.run_migrations()


# The app passes its own connection; the command line opens one from DATABASE_URL.
connection = config.attributes.get("connection")
if connection is not None:
    run(connection)
else:
    engine = build_engine(get_settings().database_url)
    with engine.connect() as conn:
        run(conn)
    engine.dispose()
