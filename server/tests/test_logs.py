"""The log of the server says nothing about photos or people, also when something goes wrong."""

import logging
import os
import re
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest
from conftest import settings_for, shared_iam
from family import come_back, someone, way_back
from sqlalchemy import Engine

from face.logs import DiscreetFormatter

SECRET = "Anna"


class Server:
    """The program itself, because how it sets up its log is a part of what is tested."""

    def __init__(self, engine: Engine, storage: Path) -> None:
        with socket.create_server(("127.0.0.1", 0)) as free:
            port = free.getsockname()[1]
        settings = settings_for(engine.url.render_as_string(hide_password=False))
        self.process = subprocess.Popen(
            [Path(sys.executable).parent / "face-server"],
            env=os.environ
            | {
                "FACE_DATABASE_URL": settings.database_url.get_secret_value(),
                "FACE_STORAGE_DIR": str(storage),
                "FACE_PORT": str(port),
                "FACE_IAM_ADDRESS": str(settings.iam_address),
            },
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        self.client = httpx2.Client(base_url=f"http://127.0.0.1:{port}")

    def is_ready(self) -> bool:
        try:
            return self.client.get("/api/health").status_code == 200
        except httpx2.TransportError:
            return False

    def log(self) -> str:
        """Stops the server, and gives all it has said."""
        self.process.terminate()
        return self.process.communicate(timeout=20)[0]


@pytest.fixture
def storage(tmp_path: Path) -> Path:
    return tmp_path / SECRET


@pytest.fixture
def server(engine: Engine, storage: Path) -> Iterator[Server]:
    server = Server(engine, storage)
    try:
        deadline = time.monotonic() + 30
        while not server.is_ready():
            assert time.monotonic() < deadline, "did not start"
            time.sleep(0.1)
        yield server
    finally:
        server.process.kill()
        server.process.communicate()
        server.client.close()


def test_the_log_of_the_server_holds_no_searches_names_or_numbers(server: Server, storage: Path):
    owner = {"name": SECRET, "password": "a long password"}
    assert server.client.post("/api/setup", json=owner).status_code == 200
    assert server.client.get("/api/search?with=4711&from=1987-06-05").status_code == 404
    assert server.client.get("/api/people/4711").status_code == 404
    part = "zoom=9&left=0.5512&top=0.32&right=0.56&bottom=0.33"
    assert server.client.get(f"/api/map?{part}").status_code == 200
    assert server.client.get("/api/map/photos?zoom=9&column=2275&row=1331").status_code == 200
    assert server.client.get(f"/{SECRET}").status_code == 404
    shared_iam().person = someone(SECRET, "family")
    with httpx2.Client(base_url=server.client.base_url) as family:
        way = way_back(family, shared_iam())
        assert come_back(family, way).headers["location"] == "/"
        code = parse_qs(urlsplit(way).query)["code"][0]
    account = server.client.get("/api/accounts").json()["accounts"][1]["id"]
    assert server.client.delete(f"/api/accounts/{account}").status_code == 204
    # This error has the path of the folder in its text.
    storage.mkdir()
    (storage / "incoming").touch()
    answer = server.client.post(f"/api/uploads?name={SECRET}.jpg", content=b"photo")
    assert answer.status_code == 500

    log = server.log()
    for private in (SECRET, code, "4711", "1987", "long password", "photo\n", "0.5512", "2275"):
        assert private not in log
    for useful in (
        "POST /api/setup: 200",
        "GET /api/search: 404",
        "GET /api/people/{person_id}: 404",
        "GET /api/map: 200",
        "GET (no API address): 404",
        "GET /api/login/iam/back: 303",
        "DELETE /api/accounts/{account_id}: 204",
        "POST /api/uploads: failed",
    ):
        assert useful in log, log
    assert re.search(r"FileExistsError at .*uploads\.py:\d+ upload > .*uploads\.py:\d+ clear_", log)
    assert "/api/health" not in log, "Docker asks every few seconds"


def test_an_error_is_described_by_its_kind_and_place(caplog: pytest.LogCaptureFixture):
    try:
        try:
            raise KeyError(SECRET)
        except KeyError as error:
            raise ValueError(SECRET) from error
    except ValueError:
        logging.getLogger("some.library").exception("It failed")
    text = DiscreetFormatter().format(caplog.records[0])
    assert SECRET not in text
    here = r"test_logs\.py:\d+ test_an_error_is_described_by_its_kind_and_place"
    assert re.fullmatch(rf"It failed\nValueError at {here}\nKeyError at {here}", text)


def test_asyncio_does_not_show_errors_that_nobody_waited_for():
    message = f"Task exception was never retrieved\nfuture: <Task exception=ValueError('{SECRET}')>"
    record = logging.LogRecord("asyncio", logging.ERROR, "", 1, message, None, None)
    assert DiscreetFormatter().format(record) == "Task exception was never retrieved"
