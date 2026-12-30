import os
import subprocess
import time
from collections.abc import Iterator

import pytest
from pydantic import SecretStr

from face import database
from face.settings import Settings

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
        engine = database.connect(Settings(database_url=SecretStr(url)))
        deadline = time.monotonic() + 60
        while not database.is_reachable(engine):
            if time.monotonic() > deadline:
                raise TimeoutError("Postgres did not start:\n" + docker("logs", container))
            time.sleep(0.2)
        engine.dispose()
        yield url
    finally:
        docker("stop", "--time", "1", container)


@pytest.fixture
def settings(database_url: str) -> Settings:
    return Settings(database_url=SecretStr(database_url))


@pytest.fixture
def settings_without_database() -> Settings:
    return Settings(database_url=SecretStr("postgresql+psycopg://face:secret@127.0.0.1:1/face"))
