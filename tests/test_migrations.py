import os
from collections.abc import Iterator

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Engine, inspect, text

from app import models  # noqa: F401  (registers the tables)
from app.db import Base, build_engine
from app.migrations import FOREIGN_TABLES, alembic_config, include_object, migrate


@pytest.fixture
def engine(tmp_path) -> Iterator[Engine]:
    # A file, not memory: migrations open more than one connection.
    url = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{tmp_path / 'm.db'}"
    engine = build_engine(url)
    Base.metadata.drop_all(engine)
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS alembic_version"))
    yield engine
    Base.metadata.drop_all(engine)
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS alembic_version"))
    engine.dispose()


def schema_differences(engine: Engine) -> list[object]:
    with engine.connect() as conn:
        opts = {"compare_type": True, "include_object": include_object}
        context = MigrationContext.configure(conn, opts=opts)
        return list(compare_metadata(context, Base.metadata))


def current_revision(engine: Engine) -> str | None:
    with engine.connect() as conn:
        return MigrationContext.configure(conn).get_current_revision()


def test_migrations_build_the_schema_of_the_models(engine):
    migrate(engine)

    assert schema_differences(engine) == []
    assert current_revision(engine) is not None


def test_migrating_twice_changes_nothing(engine):
    migrate(engine)
    revision = current_revision(engine)

    migrate(engine)

    assert current_revision(engine) == revision


# The tables `create_all` made at startup up to version 0.5.0.
LEGACY_TABLES = ["companies", "contacts", "deals", "activities", "tasks"]


def test_a_database_made_before_migrations_is_adopted_with_its_data(engine):
    Base.metadata.create_all(engine, tables=[Base.metadata.tables[t] for t in LEGACY_TABLES])
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO companies (name, created_at) VALUES ('Kibo', '2026-01-01')"))

    migrate(engine)

    assert schema_differences(engine) == []
    with engine.connect() as conn:
        assert conn.execute(text("SELECT name FROM companies")).scalar_one() == "Kibo"


def test_an_empty_database_gets_every_table(engine):
    migrate(engine)

    assert set(LEGACY_TABLES) <= set(inspect(engine).get_table_names())


def test_every_migration_can_be_undone(engine):
    migrate(engine)
    config = alembic_config()

    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "base")

    assert set(inspect(engine).get_table_names()) - FOREIGN_TABLES <= {"alembic_version"}
    migrate(engine)
    assert schema_differences(engine) == []
