"""Database migrations, managed with Alembic."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, inspect

# Tables the PostgreSQL checkpointer creates and migrates itself (app.actions.checkpoints).
FOREIGN_TABLES = frozenset(
    {"checkpoints", "checkpoint_blobs", "checkpoint_writes", "checkpoint_migrations"}
)


def include_object(
    obj: object, name: str | None, type_: str, reflected: bool, compare_to: object
) -> bool:
    """Leave the checkpointer's tables, and their indexes, out of the comparison."""
    if not reflected or compare_to is not None:
        return True
    if type_ == "table":
        return name not in FOREIGN_TABLES
    table = getattr(getattr(obj, "table", None), "name", None)
    return table not in FOREIGN_TABLES


# The revision that matches the tables `create_all` used to make before migrations existed.
BASELINE = "0001"


def alembic_config() -> Config:
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).parent))
    return config


def migrate(engine: Engine) -> None:
    """Bring the database up to the latest revision.

    A database created before migrations has the tables but no history: it is marked as
    the baseline first, so the first migration doesn't try to create them again.
    """
    config = alembic_config()
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        tables = set(inspect(connection).get_table_names())
        if "alembic_version" not in tables and "contacts" in tables:
            command.stamp(config, BASELINE)
        command.upgrade(config, "head")
