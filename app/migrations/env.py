"""Alembic environment: the app's metadata and database, online mode only."""

from alembic import context
from sqlalchemy import Connection

from app import models  # noqa: F401  (registers the tables)
from app.config import get_settings
from app.db import Base, build_engine

config = context.config


# Tables the PostgreSQL checkpointer creates and migrates itself (app.actions.checkpoints).
FOREIGN_TABLES = ("checkpoints", "checkpoint_blobs", "checkpoint_writes", "checkpoint_migrations")


def _ours(obj: object, name: str | None, type_: str, reflected: bool, compare_to: object) -> bool:
    """Leave the checkpointer's tables out of the comparison with the models."""
    return not (type_ == "table" and reflected and compare_to is None and name in FOREIGN_TABLES)


def run(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=Base.metadata,
        # SQLite can't alter a column in place: batch mode copies the table instead.
        render_as_batch=connection.dialect.name == "sqlite",
        compare_type=True,
        include_object=_ours,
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
