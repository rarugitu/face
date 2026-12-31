import os
import subprocess
import time
import uuid
from collections.abc import Iterator
from functools import cache

import pytest
from fake_iam import FakeIam
from pydantic import SecretStr
from sqlalchemy import Engine, make_url, text

from face import database
from face.settings import Settings
from face.update_database import update

IMAGE = "pgvector/pgvector:pg18-trixie"


def docker(*arguments: str) -> str:
    return subprocess.run(
        ["docker", *arguments], check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    """A real, empty Postgres that disappears after the tests. Needs Docker."""
    if url := os.environ.get("FACE_TEST_DATABASE_URL"):
        yield url
        return
    container = docker(
        *("run", "--detach", "--rm", "--platform", "linux/arm64"),
        *("--env", "POSTGRES_PASSWORD=test", "--publish", "127.0.0.1::5432"),
        *("--tmpfs", "/var/lib/postgresql", IMAGE),
    )
    try:
        address = docker("port", container, "5432/tcp").splitlines()[0]
        url = f"postgresql+psycopg://postgres:test@{address}/postgres"
        engine = database.connect(settings_for(url))
        deadline = time.monotonic() + 60
        while not database.is_reachable(engine):
            if time.monotonic() > deadline:
                raise TimeoutError("Postgres did not start:\n" + docker("logs", container))
            time.sleep(0.2)
        engine.dispose()
        yield url
    finally:
        docker("stop", "--time", "1", container)


class Databases:
    """Makes separate databases for tests, and removes them afterwards."""

    def __init__(self, url: str) -> None:
        self._url = make_url(url)
        self._main = database.connect(settings_for(url)).execution_options(
            isolation_level="AUTOCOMMIT"
        )
        self._made: list[tuple[str, Engine]] = []

    def create(self, template: str = "template1") -> Engine:
        name = f"face_test_{uuid.uuid4().hex}"
        with self._main.connect() as connection:
            connection.execute(text(f"CREATE DATABASE {name} TEMPLATE {template}"))
        url = self._url.set(database=name).render_as_string(hide_password=False)
        engine = database.connect(settings_for(url))
        self._made.append((name, engine))
        return engine

    def remove(self, keep: int = 0) -> None:
        """Removes the newest databases, until only `keep` are left."""
        while len(self._made) > keep:
            name, engine = self._made.pop()
            engine.dispose()
            with self._main.connect() as connection:
                connection.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))

    def __len__(self) -> int:
        return len(self._made)


@cache
def shared_iam() -> FakeIam:
    """One for all tests that only need family members. It ends with the tests."""
    iam = FakeIam()
    iam.start()
    return iam


def settings_for(url: str) -> Settings:
    # "testserver" is what the client of the tests calls it.
    return Settings(
        database_url=SecretStr(url),
        allowed_hosts="testserver, face.test",
        iam_address=shared_iam().address,
    )


@pytest.fixture(scope="session")
def databases(database_url: str) -> Iterator[Databases]:
    databases = Databases(database_url)
    yield databases
    databases.remove()


@pytest.fixture(scope="session")
def template(databases: Databases) -> str:
    """The name of a database with all tables. Copying it is much quicker than making a new one."""
    engine = databases.create()
    update(engine)
    engine.dispose()
    assert engine.url.database
    return engine.url.database


@pytest.fixture
def empty_database(databases: Databases) -> Iterator[Engine]:
    """A database without tables."""
    before = len(databases)
    yield databases.create()
    databases.remove(keep=before)


@pytest.fixture
def engine(databases: Databases, template: str) -> Iterator[Engine]:
    """A database with all tables and no data, for one test."""
    before = len(databases)
    yield databases.create(template)
    databases.remove(keep=before)


@pytest.fixture
def settings(database_url: str) -> Settings:
    return settings_for(database_url)


@pytest.fixture
def settings_without_database() -> Settings:
    return settings_for("postgresql+psycopg://face:secret@127.0.0.1:1/face")
