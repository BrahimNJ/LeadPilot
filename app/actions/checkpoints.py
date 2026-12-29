"""Where a paused proposal waits: LangGraph's checkpointer, chosen from DATABASE_URL.

- PostgreSQL: the same database, in the tables LangGraph creates and migrates itself
  (`checkpoints`, `checkpoint_blobs`, `checkpoint_writes`, `checkpoint_migrations`). Every
  instance of the app reads the same state, so any of them can resume a proposal.
- A SQLite file: a file next to it, `<database>.checkpoints`, so the app's own schema stays
  as Alembic made it.
- Anything else (in-memory SQLite): memory, gone with the process. Tests use it.
"""

import sqlite3
from collections.abc import Callable
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy.engine import make_url

Close = Callable[[], None]


def open_checkpointer(database_url: str) -> tuple[BaseCheckpointSaver[Any], Close]:
    """A ready checkpointer for this database, and how to close it."""
    url = make_url(database_url)
    if url.get_backend_name() == "postgresql":
        return _postgres(url.set(drivername="postgresql").render_as_string(hide_password=False))
    if url.get_backend_name() == "sqlite" and url.database not in (None, "", ":memory:"):
        return _sqlite(f"{url.database}.checkpoints")
    return InMemorySaver(), lambda: None


def _postgres(conninfo: str) -> tuple[BaseCheckpointSaver[Any], Close]:
    from langgraph.checkpoint.postgres import PostgresSaver
    from psycopg.rows import dict_row
    from psycopg_pool import ConnectionPool

    # The settings PostgresSaver expects from its connections.
    pool: ConnectionPool[Any] = ConnectionPool(
        conninfo,
        min_size=1,
        max_size=4,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
        open=True,
    )
    saver = PostgresSaver(pool)
    saver.setup()
    return saver, pool.close


def _sqlite(path: str) -> tuple[BaseCheckpointSaver[Any], Close]:
    from langgraph.checkpoint.sqlite import SqliteSaver

    # The saver serialises its own access with a lock, so the connection may cross threads.
    connection = sqlite3.connect(path, check_same_thread=False)
    saver = SqliteSaver(connection)
    saver.setup()
    return saver, connection.close
