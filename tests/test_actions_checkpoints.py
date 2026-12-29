"""A paused proposal must survive the process that paused it: here, a new checkpointer
opened on the same database plays the next process."""

import os
from datetime import date

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from sqlalchemy import text

from app.actions.checkpoints import open_checkpointer
from app.actions.graph import Deps, build
from app.actions.proposers import OfflineProposer
from app.migrations import FOREIGN_TABLES
from tests.crm_records import kibo


def pause_then_resume_elsewhere(url, session):
    crm = kibo(session)
    # The PostgreSQL saver's first setup creates indexes CONCURRENTLY, which waits for every
    # open transaction: this session's included.
    session.commit()
    deps = Deps(session, OfflineProposer(), date(2026, 12, 29))
    config = {"configurable": {"thread_id": f"t-{os.getpid()}-{id(session)}"}}

    saver, close = open_checkpointer(url)
    build(saver).invoke(
        {"contact_id": crm.contact.id, "deal_id": None, "goal": None, "revisions": 0},
        config,
        context=deps,
    )
    close()

    saver, close = open_checkpointer(url)  # a fresh process, the same database
    try:
        graph = build(saver)
        assert graph.get_state(config).next == ("review",)
        graph.invoke(Command(resume={"decision": "approve"}), config, context=deps)
        return graph.get_state(config).values["results"]
    finally:
        close()


def test_in_memory_sqlite_keeps_checkpoints_in_memory():
    saver, close = open_checkpointer("sqlite://")
    close()
    assert isinstance(saver, InMemorySaver)


def test_a_sqlite_file_keeps_them_in_a_file_beside_it(tmp_path, session):
    url = f"sqlite:///{(tmp_path / 'crm.db').as_posix()}"

    results = pause_then_resume_elsewhere(url, session)

    assert [r["status"] for r in results] == ["done", "done"]
    assert (tmp_path / "crm.db.checkpoints").exists()
    assert not (tmp_path / "crm.db").exists()  # the app's own file is left alone


@pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL", "").startswith("postgresql"),
    reason="needs TEST_DATABASE_URL on PostgreSQL",
)
def test_postgresql_keeps_them_in_the_same_database(session):
    try:
        results = pause_then_resume_elsewhere(os.environ["TEST_DATABASE_URL"], session)
    finally:
        session.rollback()
        # Leave the shared test database as the other tests expect it.
        tables = ", ".join(sorted(FOREIGN_TABLES))
        session.execute(text(f"DROP TABLE IF EXISTS {tables}"))
        session.commit()

    assert [r["status"] for r in results] == ["done", "done"]
