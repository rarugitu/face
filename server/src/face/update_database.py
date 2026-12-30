"""Applies database changes and loads the list of towns. Runs before a new version starts.

All database changes are applied in one transaction: either all of them succeed, or nothing changes.
There is no way back to an older version, except restoring a backup.
"""

import argparse
import logging

from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, Engine

from face import database, places
from face.settings import Settings


def alembic_config() -> Config:
    config = Config()
    config.set_main_option("script_location", "face:migrations")
    return config


def update(engine: Engine, to: str = "head") -> None:
    with engine.begin() as connection:
        apply(connection, to)


def apply(connection: Connection, to: str = "head") -> None:
    """As a part of the caller's transaction."""
    config = alembic_config()
    config.attributes["connection"] = connection
    command.upgrade(config, to)


def draft(engine: Engine, number: str, message: str) -> None:
    """Writes a new migration by comparing face/tables.py with an up-to-date database."""
    config = alembic_config()
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.revision(config, message, autogenerate=True, rev_id=number)


def main() -> None:
    parser = argparse.ArgumentParser(prog="face-update-database")
    parser.add_argument(
        "--draft",
        nargs=2,
        metavar=("NUMBER", "MESSAGE"),
        help="for developers: write a new migration instead",
    )
    arguments = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    engine = database.connect(Settings())  # pyright: ignore[reportCallIssue]  # from environment
    update(engine)
    if arguments.draft:
        draft(engine, *arguments.draft)
    else:
        places.load(engine)
