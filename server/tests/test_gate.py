"""What is sent away before anything of it is read."""

import asyncio
import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from conftest import settings_for
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from face import gate
from face.app import create_app
from face.settings import Settings

OWNER = {"name": "Owner", "password": "a long password"}


@pytest.fixture
def app(engine: Engine, tmp_path: Path) -> FastAPI:
    (tmp_path / "index.html").write_text("the page")
    settings = settings_for(engine.url.render_as_string(hide_password=False))
    return create_app(settings.model_copy(update={"web_dir": tmp_path, "storage_dir": tmp_path}))


@pytest.fixture
def stranger(app: FastAPI) -> TestClient:
    return TestClient(app)


@pytest.fixture
def owner(app: FastAPI) -> TestClient:
    client = TestClient(app)
    assert client.post("/api/setup", json=OWNER).status_code == 200
    return client


class Body:
    """A large body without a Content-Length, that knows how much of it was read."""

    def __init__(self, parts: int = 50) -> None:
        self.parts = parts
        self.read = 0

    def __iter__(self) -> Iterator[bytes]:
        for _ in range(self.parts):
            self.read += 1
            yield b" " * 100_000


# Other websites


@pytest.mark.parametrize(
    "host", ["evil.example", "evil.example:8080", "127.0.0.1.evil.example", ""]
)
def test_another_name_for_this_computer_is_refused(stranger: TestClient, host: str):
    """DNS rebinding: the browser believes that both are the same website."""
    headers = {"Host": host, "Sec-Fetch-Site": "same-origin"}
    assert stranger.post("/api/setup", json=OWNER, headers=headers).status_code == 400
    assert stranger.get("/api/session", headers=headers).status_code == 400
    assert stranger.get("/", headers=headers).status_code == 400
    assert stranger.get("/api/session").json()["needs_setup"] is True


@pytest.mark.parametrize("host", ["127.0.0.1:8080", "localhost:5173", "LOCALHOST", "127.0.0.1"])
def test_this_computer_is_always_allowed(settings: Settings, host: str):
    client = TestClient(create_app(settings.model_copy(update={"allowed_hosts": ""})))
    assert client.get("/api/health", headers={"Host": host}).status_code == 200
    assert client.get("/api/health").status_code == 400, "the name that the tests use"


def test_a_setting_allows_other_names(monkeypatch: pytest.MonkeyPatch, settings: Settings):
    url = settings.database_url.get_secret_value()
    monkeypatch.setenv("FACE_DATABASE_URL", url)
    monkeypatch.setenv("FACE_ALLOWED_HOSTS", "face.home, nas.home")
    client = TestClient(create_app(Settings()))  # pyright: ignore[reportCallIssue]
    codes = [
        client.get("/api/health", headers={"Host": host}).status_code
        for host in ("face.home", "nas.home:443", "localhost", "home")
    ]
    assert codes == [200, 200, 200, 400]


# Bodies


@pytest.mark.parametrize(
    ("address", "headers", "status"),
    [
        ("/api/setup", {"Sec-Fetch-Site": "cross-site"}, 403),
        ("/api/uploads?name=a.jpg", {"Sec-Fetch-Site": "same-site"}, 403),
        ("/api/people", {}, 401),
        ("/api/uploads?name=a.jpg", {}, 401),
        ("/api/search/example", {}, 401),
    ],
)
def test_nothing_is_read_from_those_who_are_not_welcome(
    app: FastAPI, address: str, headers: dict[str, str], status: int
):
    """The client of the tests reads bodies itself, so this one talks to the app directly."""
    reads, statuses = ask(app, address, headers | {"Content-Type": "application/json"}, Body())
    assert (reads, statuses) == (0, [status])


@pytest.mark.parametrize("announced", [False, True])
def test_no_more_is_read_than_json_may_have(app: FastAPI, announced: bool):
    headers = {"Content-Type": "application/json"}
    if announced:
        headers["Content-Length"] = "5000000"
    reads, statuses = ask(app, "/api/login", headers, Body())
    assert statuses == [413]
    assert reads <= gate.MAX_JSON // 100_000 + 1


def ask(app: FastAPI, address: str, headers: dict[str, str], body: Body) -> tuple[int, list[int]]:
    """Sends a request as the server does. Gives how many parts were read, and the status."""
    parts = iter(body)
    statuses: list[int] = []

    async def receive() -> dict[str, object]:
        part = next(parts, None)
        return {"type": "http.request", "body": part or b"", "more_body": part is not None}

    async def send(message: dict[str, object]) -> None:
        if message["type"] == "http.response.start":
            assert isinstance(message["status"], int)
            statuses.append(message["status"])

    path, _, query = address.partition("?")
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "root_path": "",
        "query_string": query.encode(),
        "headers": [
            (name.lower().encode(), value.encode())
            for name, value in ({"Host": "localhost"} | headers).items()
        ],
        "client": ("127.0.0.1", 1),
        "server": ("127.0.0.1", 8080),
    }
    asyncio.run(app(scope, receive, send))  # pyright: ignore[reportArgumentType]
    return body.read, statuses


def test_the_largest_action_still_fits(owner: TestClient):
    body = {"faces": [10**12 + number for number in range(10_000)]}
    assert len(json.dumps(body)) < gate.MAX_JSON / 4
    assert owner.post("/api/people", json=body).status_code == 404


def test_broken_json_gets_a_stranger_nowhere(stranger: TestClient, owner: TestClient):
    headers = {"Content-Type": "application/json"}
    assert stranger.post("/api/people", content=b"{", headers=headers).status_code == 401
    assert owner.post("/api/people", content=b"{", headers=headers).status_code == 422
