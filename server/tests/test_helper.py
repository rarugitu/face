"""S6: another computer of the owner helps with a long scan."""

import contextlib
import http.client
import io
import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from conftest import shared_iam
from fake_scanner import FakeRecognizer
from family import log_in, someone
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import get
from PIL import Image
from sqlalchemy import Engine
from test_accounts import let_visitors_look
from test_scan import BLACK, BLUE, GREEN, RED, WHITE, Library, load_real_models, picture, wait_until

from face import helper_routes, helpers, matching, reach, recognition, scan, scan_helper
from face.app import create_app, make_server
from face.folders import PhotoFolders
from face.helper_connection import Address, Face, Hopeless
from face.login import hash_token
from face.photos import SkipReason
from face.scan_helper import MB, Helper, Pace, Plan, Room
from face.version import this_version

TESTS = Path(__file__).parent
MODELS = TESTS.parent / ".models"
VERSION = {"Face-Version": this_version()}
OWNER = someone("boss", "owner")
RealWorker = scan_helper.Worker


@pytest.fixture(autouse=True)
def fake_model(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    if "real_models" in request.keywords:
        return
    fake = FakeRecognizer()
    monkeypatch.setattr(recognition, "load", lambda models, threads=None: fake)  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
    monkeypatch.setattr(matching, "RULES", matching.Rules(fake.model, 0.7, 0.5, 0.7, size=2))


@pytest.fixture
def library(engine: Engine, tmp_path: Path) -> Library:
    return Library(engine, tmp_path)


@pytest.fixture
def app(library: Library) -> FastAPI:
    return create_app(library.settings)


@pytest.fixture
def owner(app: FastAPI) -> TestClient:
    return log_in(app, OWNER)


def start(client: TestClient) -> dict[str, Any]:
    answer = client.post("/api/helper/login", json={}, headers=VERSION)
    assert answer.status_code == 200
    return answer.json()


def allow(client: TestClient, code: str) -> int:
    return client.post("/api/helpers", json={"code": code}).status_code


def ask(client: TestClient, secret: str) -> tuple[int, str | None]:
    answer = client.post("/api/helper/login/token", json={"secret": secret})
    return answer.status_code, answer.json().get("token")


class Command:
    """A helper without any program behind it, that can say what it likes."""

    def __init__(self, app: FastAPI, owner: TestClient) -> None:
        self.client = TestClient(app)
        attempt = start(self.client)
        assert allow(owner, attempt["code"]) == 204
        status, token = ask(self.client, attempt["secret"])
        assert status == 200 and token
        self.token = token
        self.headers = {**VERSION, "Authorization": f"Bearer {token}"}

    def take(self) -> tuple[str, bytes] | None:
        answer = self.client.post("/api/helper/photos", headers=self.headers)
        assert answer.status_code == 200
        key = answer.headers.get("Face-Photo")
        return (key, answer.content) if key else None

    def send(self, key: str, body: bytes) -> int:
        address = f"/api/helper/photos/{key}"
        return self.client.put(address, content=body, headers=self.headers).status_code

    def post(self, what: str, *keys: str):
        body = {"photos": keys}
        return self.client.post(f"/api/helper/{what}", json=body, headers=self.headers)


@pytest.fixture
def command(app: FastAPI, owner: TestClient) -> Command:
    return Command(app, owner)


FOUND: dict[str, Any] = {
    "left": 0.1,
    "top": 0.1,
    "right": 0.2,
    "bottom": 0.3,
    "landmarks": [0.2] * 10,
    "confidence": 0.9,
    "vector": [1.0, 0.0],
}


def result(rest: bytes | None = None, face: dict[str, Any] | None = None, **other: Any) -> bytes:
    """What a helper says about picture(RED), or something else."""
    said = {
        "width": 64,
        "height": 32,
        "taken_at": None,
        "latitude": None,
        "longitude": None,
        "model": matching.RULES.model,
        "faces": [{**FOUND, **(face or {})}],
        "profile_size": 0,
        **other,
    }
    line = json.dumps({"outcome": "scanned", "picture": said}).encode()
    return line + b"\n" + (bytes(64 * 32 * 3) if rest is None else rest)


def say(**said: Any) -> bytes:
    return json.dumps(said).encode()


# Logging in


def test_the_owner_allows_a_command_that_then_gets_a_token_once(app: FastAPI, owner: TestClient):
    stranger = TestClient(app)
    attempt = start(stranger)
    assert ask(stranger, attempt["secret"]) == (200, None)
    typed = attempt["code"].lower().replace("-", " ")
    assert allow(owner, typed) == 204
    status, token = ask(stranger, attempt["secret"])
    assert status == 200 and token
    assert ask(stranger, attempt["secret"])[0] == 410, "used up"
    assert allow(owner, attempt["code"]) == 404
    listed = owner.get("/api/helpers").json()
    assert len(listed["helpers"]) == 1 and listed["may_allow"]
    assert token not in json.dumps(listed)


def test_only_hashes_are_stored(library: Library, app: FastAPI, owner: TestClient):
    attempt = start(owner)
    command = Command(app, owner)
    rows = str(library.ask("SELECT a::text FROM helper_attempts a"))
    rows += str(library.ask("SELECT l::text FROM helper_logins l"))
    for secret in (attempt["secret"], attempt["code"].replace("-", ""), command.token):
        assert secret not in rows and secret.encode().hex() not in rows


def test_an_attempt_ends_after_ten_minutes(library: Library, app: FastAPI, owner: TestClient):
    late, allowed = start(owner), start(owner)
    assert allow(owner, allowed["code"]) == 204
    library.run("UPDATE helper_attempts SET expires_at = now() - interval '1 second'")
    assert allow(owner, late["code"]) == 404
    for attempt in (late, allowed):
        assert ask(owner, attempt["secret"])[0] == 410


def test_a_password_is_not_enough(library: Library):
    """The first account can also log in with a password, but only iam counts here."""
    with_password = library.client
    assert with_password.get("/api/helpers").json()["may_allow"] is False
    answer = with_password.post("/api/helpers", json={"code": start(with_password)["code"]})
    assert (answer.status_code, answer.json()["detail"]) == (403, "only through iam")


def test_family_members_and_visitors_cannot_allow_it(
    app: FastAPI, owner: TestClient, library: Library
):
    eve, visitor = log_in(app, someone("eve", "family")), TestClient(app)
    let_visitors_look(owner)
    attempt = start(visitor)
    assert allow(eve, attempt["code"]) == 403
    assert allow(visitor, attempt["code"]) == 401
    for client, status in ((eve, 403), (visitor, 401)):
        assert client.get("/api/helpers").status_code == status
        assert client.delete("/api/helpers/1").status_code == status
    assert library.count("helper_attempts WHERE user_id IS NOT NULL") == 0


def test_another_website_cannot_allow_it(owner: TestClient):
    code = start(owner)["code"]
    headers = {"Sec-Fetch-Site": "cross-site"}
    answer = owner.post("/api/helpers", json={"code": code}, headers=headers)
    assert answer.status_code == 403


def test_guessing_codes_becomes_slow(owner: TestClient):
    code = start(owner)["code"]
    assert [allow(owner, "BBBB-BBBB") for _ in range(6)] == [404] * 5 + [429]
    assert allow(owner, code) == 429


def test_a_foreign_secret_leads_nowhere(owner: TestClient):
    mine, other = start(owner), start(owner)
    assert allow(owner, mine["code"]) == 204
    assert ask(owner, other["secret"]) == (200, None)
    assert ask(owner, "made up")[0] == 410
    assert ask(owner, mine["code"])[0] == 410, "the code is not the secret"


def test_asking_all_the_time_is_refused(owner: TestClient):
    secret = start(owner)["secret"]
    assert [ask(owner, secret)[0] for _ in range(2)] == [200, 429]


def test_strangers_cannot_fill_the_database(
    library: Library, app: FastAPI, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(helper_routes, "MOST_ATTEMPTS", 3)
    stranger = TestClient(app)
    attempts = [start(stranger) for _ in range(5)]
    assert library.count("helper_attempts") == 3
    assert ask(stranger, attempts[0]["secret"])[0] == 410
    assert ask(stranger, attempts[-1]["secret"])[0] == 200


def test_without_iam_there_are_no_such_addresses(library: Library):
    client = TestClient(create_app(library.settings.model_copy(update={"iam_address": None})))
    assert client.post("/api/helper/login", json={}, headers=VERSION).status_code == 404


def test_iam_leads_back_to_the_page_and_to_no_other(app: FastAPI, owner: TestClient):
    def lands(query: str) -> str:
        client = TestClient(app)
        shared_iam().person = OWNER
        there = client.get(f"/api/login/iam{query}", follow_redirects=False)
        assert there.status_code == 303
        back = get(there.headers["location"], follow_redirects=False).headers["location"]
        return client.get(back, follow_redirects=False).headers["location"]

    assert lands("") == "/"
    assert lands("?to=help-scan") == "/help-scan"
    for other in ("https://evil.example", "//evil.example", "help-scan/..", ""):
        answer = TestClient(app).get("/api/login/iam", params={"to": other}, follow_redirects=False)
        assert answer.status_code == 422, other


def test_the_page_is_still_known_after_going_to_the_right_name(library: Library):
    settings = library.settings.model_copy(update={"address": "https://face.test"})
    client = TestClient(create_app(settings))
    answer = client.get("/api/login/iam?to=help-scan", follow_redirects=False)
    assert answer.headers["location"] == "https://face.test/api/login/iam?to=help-scan"


# What the token is good for


def test_a_token_is_only_good_for_helping(app: FastAPI, command: Command, owner: TestClient):
    stranger = TestClient(app)
    for headers in (
        {"Authorization": f"Bearer {command.token}"},
        {"Cookie": f"face_session={command.token}"},
    ):
        assert stranger.get("/api/photos", headers=headers).status_code == 401
        assert stranger.get("/api/helpers", headers=headers).status_code == 401
        assert stranger.post("/api/people", json={}, headers=headers).status_code == 401
    cookie = owner.cookies["face_session"]
    for headers in ({}, {"Authorization": f"Bearer {cookie}"}):
        for what in ("photos", "alive", "stop"):
            answer = owner.post(
                f"/api/helper/{what}", json={"photos": []}, headers=VERSION | headers
            )
            assert answer.status_code == 401
        answer = owner.put("/api/helper/photos/x", content=b"{}", headers=VERSION | headers)
        assert answer.status_code == 401


def test_a_token_ends(library: Library, app: FastAPI, owner: TestClient):
    def works(command: Command) -> bool:
        return command.post("alive").status_code == 200

    commands = [Command(app, owner) for _ in range(4)]
    assert all(works(command) for command in commands)
    [(seconds,)] = library.ask(
        "SELECT max(extract(epoch FROM expires_at - now())) FROM helper_logins"
    )
    assert 0 < float(str(seconds)) <= 24 * 60 * 60

    assert commands[0].post("stop").status_code == 204
    assert not works(commands[0]), "it stopped by itself"

    newest = owner.get("/api/helpers").json()["helpers"][0]["id"]
    assert owner.delete(f"/api/helpers/{newest}").status_code == 204
    assert not works(commands[3]), "the owner ended it"
    assert works(commands[1])

    library.run("UPDATE helper_logins SET expires_at = now() WHERE id = 2")
    assert not works(commands[1]), "after a day"

    assert works(commands[2])
    change = {"current": "a long password", "new": "another long password"}
    assert library.client.post("/api/password", json=change).status_code == 204
    assert not works(commands[2]), "the owner changed the password"
    assert owner.get("/api/session").json()["account"] is None


def test_another_version_is_refused(command: Command):
    for headers in ({"Face-Version": "older"}, {}):
        headers |= {"Authorization": f"Bearer {command.token}"}
        assert command.client.post("/api/helper/login", headers=headers).status_code == 409
        assert command.client.post("/api/helper/photos", headers=headers).status_code == 409


# Lending and taking back


def test_a_photo_is_lent_and_its_result_stored(library: Library, command: Command):
    library.upload(picture(RED))
    taken = command.take()
    assert taken and taken[1] == picture(RED)
    assert command.take() is None, "nobody gets it twice"
    assert not library.scanner().scan_next()
    assert command.send(taken[0], result()) == 204
    assert list(library.jobs().values()) == [("done", 0, None)]
    assert (library.count("photos"), library.count("faces"), library.count("leases")) == (1, 1, 0)
    assert library.previews_fit()
    assert command.send(taken[0], result()) == 410


def test_nobody_gets_a_photo_that_the_scanner_works_on(library: Library, command: Command):
    library.upload(picture(RED))
    photos = library.scanner()
    with library.engine.connect() as connection:
        assert photos.take(connection)
        assert command.take() is None
        connection.detach()


def test_a_lease_ends_unless_the_helper_is_alive(library: Library, command: Command):
    library.upload(picture(RED))
    library.upload(picture(GREEN), "b.png")
    first, second = command.take(), command.take()
    assert first and second
    library.run("UPDATE leases SET ends_at = now() + interval '1 second'")
    left = command.post("alive", first[0]).json()
    assert (left["total"], left["waiting"], left["done"]) == (2, 2, 0)
    library.run("UPDATE leases SET ends_at = now() WHERE ends_at < now() + interval '1 minute'")
    photos = library.scanner()
    assert photos.scan_next()
    assert not photos.scan_next()
    assert command.send(second[0], result()) == 410, "the scanner has done it"
    assert command.send(first[0], result()) == 204
    assert sorted(library.jobs().values(), key=str) == [("done", 0, None), ("done", 1, None)]


def test_a_late_result_counts_if_nobody_else_was_quicker(library: Library, command: Command):
    library.upload(picture(RED))
    taken = command.take()
    assert taken
    library.run("UPDATE leases SET ends_at = now() - interval '1 hour'")
    assert command.send(taken[0], result()) == 204


def test_stopping_gives_photos_back_without_counting(library: Library, command: Command):
    library.upload(picture(RED))
    taken = command.take()
    assert taken
    assert command.post("stop", taken[0]).status_code == 204
    assert list(library.jobs().values()) == [("waiting", 0, None)]
    assert library.scanner().scan_next()


def test_a_photo_that_fails_again_and_again_is_skipped(
    library: Library, command: Command, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(helpers, "RETRY_AFTER", 0)
    library.upload(picture(RED))
    for attempts in (1, 2, 3):
        taken = command.take()
        assert taken
        assert command.send(taken[0], say(outcome="failed")) == 204
        [job] = library.jobs().values()
        assert job == (("skipped", 3, "failed") if attempts == 3 else ("waiting", attempts, None))
    assert command.take() is None


def test_a_photo_that_is_too_large_for_the_helper_is_left_to_the_scanner(
    library: Library, command: Command
):
    library.upload(picture(RED))
    taken = command.take()
    assert taken and command.send(taken[0], say(outcome="too much")) == 204
    assert command.take() is None
    assert library.scanner().scan_next()
    assert list(library.jobs().values()) == [("done", 1, None)]


def test_a_skipped_photo_keeps_the_reason(library: Library, command: Command):
    library.upload(picture(RED))
    taken = command.take()
    assert taken and command.send(taken[0], say(outcome="skipped", reason="damaged")) == 204
    assert list(library.jobs().values()) == [("skipped", 0, "damaged")]


def test_a_known_photo_stays_as_it_is(library: Library, command: Command):
    """A7: whatever the helper says, the server knows the photo by its own reading of the file."""
    library.add("one.png", picture(RED))
    library.add("copy.png", picture(RED))
    library.check()
    taken = [command.take(), command.take()]
    before = None
    for lent, said in zip(taken, (result(), result(faces=[], width=64)), strict=True):
        assert lent and command.send(lent[0], said) == 204
        before = before or library.stored()[0][1:]
    assert library.count("photos") == 1
    assert [row[1:] for row in library.stored()] == [before] * 2


def test_a_photo_deleted_meanwhile_does_not_come_back(library: Library, command: Command):
    number = library.upload(picture(RED))
    taken = command.take()
    assert taken
    assert library.client.delete(f"/api/uploads/{number}").status_code == 204
    assert command.send(taken[0], result()) == 410
    assert library.count("photos") == 0
    assert library.previews_fit()


def test_a_file_that_changed_meanwhile_waits_again(library: Library, command: Command):
    library.add("one.png", picture(RED))
    library.check()
    taken = command.take()
    assert taken
    library.add("one.png", picture(WHITE, 5))
    library.check()
    assert command.send(taken[0], result()) == 204
    assert library.count("photos") == 0
    assert library.jobs() == {"one.png": ("waiting", 0, None)}


def test_what_the_server_cannot_read(library: Library, command: Command):
    (library.root / "real.png").write_bytes(picture(BLUE))
    for name in ("gone.png", "link.png", "good.png"):
        library.add(name, picture(RED, len(name)))
    library.check()
    (library.root / "gone.png").unlink()
    (library.root / "link.png").unlink()
    (library.root / "link.png").symlink_to(library.root / "real.png")
    seen: list[bytes] = []
    while taken := command.take():
        seen.append(taken[1])
        assert command.send(taken[0], say(outcome="skipped", reason="damaged")) == 204
    assert sorted(seen) == sorted([picture(RED, 8), picture(BLUE)])
    assert library.jobs()["gone.png"] == library.jobs()["link.png"] == ("waiting", 0, None)
    assert library.ask("SELECT check_requested_at IS NOT NULL FROM sources") == [(True,)]


def test_a_nas_that_is_off_holds_nobody_up(
    library: Library, command: Command, owner: TestClient, monkeypatch: pytest.MonkeyPatch
):
    library.add("one.png", picture(RED))
    library.check()
    library.upload(picture(GREEN))
    monkeypatch.setattr(reach, "PATIENCE", 0.2)
    let_go = threading.Event()
    real = os.open

    def hang(path: Any, *more: Any, **options: Any) -> int:
        if str(path).startswith(str(library.root)):
            let_go.wait(20)
        return real(path, *more, **options)

    monkeypatch.setattr(os, "open", hang)
    try:
        before = time.monotonic()
        taken = command.take()
        assert taken and taken[1] == picture(GREEN), "goes on with the uploads"
        assert command.take() is None
        assert command.post("alive").json()["folder_off"] is True
        assert owner.get("/api/photos").status_code == 200
        assert time.monotonic() - before < 5
    finally:
        let_go.set()
    assert library.jobs()["one.png"] == ("waiting", 0, None)


def test_a_full_disk_costs_no_attempt(
    library: Library, command: Command, monkeypatch: pytest.MonkeyPatch
):
    def full(*_: object) -> Path:
        raise OSError(28, "full")

    monkeypatch.setattr(scan.WaitingList, "write_preview", full)
    library.upload(picture(RED))
    taken = command.take()
    assert taken and command.send(taken[0], result()) == 204
    assert list(library.jobs().values()) == [("waiting", 0, None)]
    assert command.take() is None, "waits before it tries again"


# What a helper says is not trusted


@pytest.mark.parametrize(
    "said",
    [
        b"",
        b"nonsense",
        b"{}",
        say(outcome="scanned"),
        say(outcome="skipped"),
        say(outcome="skipped", reason="no access"),
        say(outcome="failed", reason="damaged"),
        say(outcome="failed") + b"\nmore",
        say(outcome="failed", job=1),
        lambda: result(b""),
        lambda: result(bytes(64 * 32 * 3 + 1)),
        lambda: result(width=65),
        lambda: result(width=0),
        lambda: result(width=-64),
        lambda: result(width=20_000, height=20_000),
        lambda: result(width=2**70),
        lambda: result(profile_size=-1),
        lambda: result(profile_size=2**40),
        lambda: result(model="another"),
        lambda: result(taken_at="yesterday"),
        lambda: result(taken_at="2020-01-01T00:00:00Z"),
        lambda: result(latitude=50.0),
        lambda: result(latitude=91.0, longitude=0.0),
        lambda: result(latitude=float("nan"), longitude=0.0),
        lambda: result(faces=[FOUND] * 2001),
        lambda: result(content_hash="00"),
        lambda: result(face={"left": 0.2}),
        lambda: result(face={"right": 1.1}),
        lambda: result(face={"left": float("nan")}),
        lambda: result(face={"confidence": float("inf")}),
        lambda: result(face={"landmarks": [0.1] * 9}),
        lambda: result(face={"landmarks": [1e300] * 10}),
        lambda: result(face={"vector": [1.0]}),
        lambda: result(face={"vector": [1.0, 0.0, 0.0]}),
        lambda: result(face={"vector": [0.0, 0.0]}),
        lambda: result(face={"vector": [1.0, 1.0]}),
        lambda: result(face={"vector": [float("nan"), 0.0]}),
    ],
)
def test_a_wrong_result_changes_nothing(
    library: Library, command: Command, said: bytes | Callable[[], bytes]
):
    library.upload(picture(RED))
    taken = command.take()
    assert taken
    assert command.send(taken[0], said() if callable(said) else said) == 422
    assert library.count("photos") == 0
    assert list(library.jobs().values()) == [("waiting", 0, None)]
    assert library.previews_fit()
    assert command.send(taken[0], result()) == 204, "the right one still counts"


def test_a_result_that_is_too_large_is_not_read(command: Command):
    read = 0

    def parts() -> Iterator[bytes]:
        nonlocal read
        for _ in range(200):
            read += 1
            yield bytes(MB)

    address = "/api/helper/photos/x"
    answer = command.client.put(address, content=parts(), headers=command.headers)
    assert answer.status_code == 413
    assert command.client.put(address, content=parts()).status_code == 401
    too_long = {**command.headers, "Content-Length": str(10**9)}
    assert command.client.put(address, content=b"", headers=too_long).status_code == 413


def test_nothing_about_a_photo_is_logged(
    library: Library, command: Command, caplog: pytest.LogCaptureFixture
):
    caplog.set_level("INFO")
    library.upload(picture(RED), "secret-garden.png")
    taken = command.take()
    assert taken and command.send(taken[0], say(outcome="failed")) == 204
    logged = "\n".join(one.getMessage() for one in caplog.records if one.name.startswith("face"))
    assert "PUT /api/helper/photos/{key}: 204" in logged
    for secret in ("secret-garden", taken[0], command.token):
        assert secret not in logged


# The command itself


class Website:
    """The whole server on a real port, and an owner who allows every helper."""

    def __init__(self, library: Library, monkeypatch: pytest.MonkeyPatch, worker: bool) -> None:
        self.library = library
        self.app = create_app(library.settings)
        self.owner = log_in(self.app, OWNER)
        self.port = 0
        self.stops: list[threading.Event] = []
        self.said: list[str] = []
        self.monkeypatch = monkeypatch
        if worker:
            self.set_worker(0)

    def set_worker(self, seconds: float) -> None:
        class Slow(RealWorker):
            def __init__(self, models: Path, threads: int) -> None:
                program = (sys.executable, str(TESTS / "fake_helper_worker.py"))
                super().__init__(models, threads, program, (str(seconds),))

        self.monkeypatch.setattr(scan_helper, "Worker", Slow)

    def start(self) -> None:
        self.server = make_server(self.app, "127.0.0.1", self.port)
        self.thread = threading.Thread(target=self.server.run)
        self.thread.start()
        wait_until(lambda: self.server.started)
        self.port = self.server.servers[0].sockets[0].getsockname()[1]

    def stop(self) -> None:
        self.server.should_exit = True
        self.server.force_exit = True
        self.thread.join(timeout=20)
        assert not self.thread.is_alive()

    @property
    def address(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def say(self, line: str) -> None:
        self.said.append(line)
        if line.startswith("Code: "):
            assert allow(self.owner, line.removeprefix("Code: ")) == 204

    def helper(self, workers: int = 2) -> Helper:
        stop = threading.Event()
        self.stops.append(stop)
        face = Face(Address.read(self.address), self.say, stop)
        return Helper(face, MODELS, Plan(workers, 50 * MB, 500 * MB), workers)


@pytest.fixture
def website(
    library: Library, request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Website]:
    monkeypatch.setattr("face.helper_connection.ASK_EVERY", 1.1)
    monkeypatch.setattr("face.helper_connection.PAUSES", (0.1, 0.2, 0.3))
    monkeypatch.setattr(scan_helper, "LOOK_AGAIN", 0.2)
    monkeypatch.setattr(scan_helper, "SAY_HOW_FAR", 0.3)
    website = Website(library, monkeypatch, "real_models" not in request.keywords)
    website.start()
    yield website
    for stop in website.stops:
        stop.set()
    website.stop()


def in_background(work: Callable[[], object]) -> threading.Thread:
    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    return thread


def fill(library: Library, count: int) -> None:
    for number in range(count):
        library.add(f"{number}.png", picture((RED, GREEN, BLUE, WHITE)[number % 4], number))
    library.check()


@pytest.mark.real_models
def test_the_whole_journey_gives_the_same_as_the_scanner(
    website: Website, library: Library, tmp_path: Path, engine: Engine
):
    """The real command as its own process, with the real models and a login through iam."""
    fixtures = TESTS / "fixtures"
    everything = (
        "SELECT encode(content_hash, 'hex'), width, height, taken_at, latitude, longitude,"
        ' "left", top, "right", bottom, landmarks, confidence, model, vector::text'
        " FROM photos p LEFT JOIN faces f ON photo_id = p.id"
        " LEFT JOIN face_vectors ON face_id = f.id"
        " ORDER BY 1, 7"
    )
    library.settings.models_dir = MODELS
    recognition.load = load_real_models

    def add_all() -> None:
        library.add("astronaut.jpg", (fixtures / "astronaut.jpg").read_bytes())
        library.add("damaged.jpg", b"\xff\xd8 nothing")
        library.check()
        library.upload((fixtures / "rotated.heic").read_bytes(), "rotated.heic")

    def outcome() -> tuple[list[tuple[object, ...]], list[bytes], list[tuple[object, ...]]]:
        files = library.storage.previews.rglob("*.jpg")
        jobs = library.ask(
            "SELECT path, state, reason FROM photo_files f"
            " JOIN scan_jobs ON photo_file_id = f.id ORDER BY path"
        )
        return library.ask(everything), sorted(file.read_bytes() for file in files), jobs

    add_all()
    library.scan_all()
    by_scanner = outcome()
    library.run("TRUNCATE photos, photo_files, uploaders, scan_jobs CASCADE")
    for file in [*library.storage.previews.rglob("*.jpg"), *library.root.iterdir()]:
        file.unlink()
    shutil.rmtree(library.storage.uploads)
    add_all()
    program = subprocess.Popen(
        [sys.executable, "-m", "face.scan_helper", website.address, "--models", MODELS],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env={},
        cwd=tmp_path,
    )
    assert program.stdout
    lines: list[str] = []
    for line in program.stdout:
        lines.append(line.strip())
        website.say(line.strip())
    assert program.wait(30) == 0, lines
    assert lines[1] == f"Open {website.address}/help-scan, log in, and type this code:"
    assert lines[-1] == "Nothing is left to scan."
    assert outcome() == by_scanner
    assert len(by_scanner[0]) == 2
    assert library.previews_fit()
    assert (library.count("helper_logins"), library.count("leases")) == (0, 0)


def test_two_helpers_and_the_scanner_share_the_work(website: Website, library: Library):
    fill(library, 60)
    website.set_worker(0.05)
    stored: list[int] = []
    real = scan.store_photo

    def store(session: Any, content_hash: bytes, picture: scan.Picture) -> int:
        stored.append(1)
        return real(session, content_hash, picture)

    website.monkeypatch.setattr(scan, "store_photo", store)
    looked: list[int] = []
    real_look = scan_helper.Worker.look_at

    def look_at(self: scan_helper.Worker, photo: bytes, room: Room) -> bytes:
        looked.append(1)
        return real_look(self, photo, room)

    website.monkeypatch.setattr(scan_helper.Worker, "look_at", look_at)
    helpers = [website.helper(), website.helper()]
    threads = [in_background(helper.run) for helper in helpers]
    wait_until(lambda: library.count("photos") > 0)
    photos = library.scanner()
    alone = 0
    while photos.scan_next():
        alone += 1
    for thread in threads:
        thread.join(30)
    assert [helper.problem for helper in helpers] == [None, None]
    assert all(helper.pace.done for helper in helpers) and alone
    assert len(stored) == library.count("photos") == 60
    assert len(looked) + alone == 60, "no photo was looked at twice"
    assert {job[0] for job in library.jobs().values()} == {"done"}  # type: ignore[index]
    assert library.previews_fit()


def test_a_killed_helper_costs_nothing(website: Website, library: Library, tmp_path: Path):
    """As when the Mac is closed: nobody says goodbye."""
    fill(library, 6)
    website.set_worker(30)
    helper = website.helper()
    in_background(helper.run)
    wait_until(lambda: library.count("leases WHERE content_hash IS NOT NULL") >= 2)
    helper.stop.set()  # without helper.leave()
    photos = library.scanner()
    while photos.scan_next():
        pass
    # Counted only now, because a request that was on its way could still get a photo.
    held = library.count("leases")
    assert held >= 2
    assert library.count("scan_jobs WHERE state = 'waiting'") == held

    def scan_after_the_leases() -> bool:
        library.run("UPDATE leases SET ends_at = now()")  # such a request can make one longer
        while photos.scan_next():
            pass
        return library.count("scan_jobs WHERE state = 'waiting'") == 0

    wait_until(scan_after_the_leases)
    assert set(library.jobs().values()) == {("done", 1, None)}
    for worker in list(helper.workers):
        helper.end(worker)


def test_stopping_the_command_gives_everything_back(website: Website, library: Library):
    fill(library, 6)
    website.set_worker(30)
    helper = website.helper()
    thread = in_background(helper.run)
    wait_until(lambda: library.count("leases WHERE content_hash IS NOT NULL") >= 2)
    before = time.monotonic()
    helper.leave()
    thread.join(5)
    assert time.monotonic() - before < 5
    wait_until(lambda: library.count("leases") == 0)
    assert library.count("helper_logins") == 0
    assert set(library.jobs().values()) == {("waiting", 0, None)}
    wait_until(lambda: all(one.process.poll() is not None for one in list(helper.workers)))


def test_ending_the_help_frees_its_photos_at_once(
    app: FastAPI, owner: TestClient, library: Library, command: Command
):
    fill(library, 1)
    other = Command(app, owner)
    taken = command.take()
    assert taken and other.take() is None
    ended = owner.get("/api/helpers").json()["helpers"][-1]["id"]
    assert owner.delete(f"/api/helpers/{ended}").status_code == 204
    assert library.count("leases") == 0
    again = other.take()
    assert again and again[1] == taken[1]


def test_a_request_that_was_on_its_way_when_the_login_ended_gets_nothing(
    library: Library, command: Command
):
    """The gate has let it through already."""
    fill(library, 1)
    assert command.post("stop").status_code == 204
    with pytest.raises(helpers.Gone):
        lending = helpers.Helpers(library.engine, library.storage, PhotoFolders(library.root))
        lending.take(hash_token(command.token))
    assert library.count("leases") == 0


def test_a_photo_that_was_cut_off_on_its_way_is_free_again(website: Website, library: Library):
    noise = Image.effect_noise((3000, 3000), 50).convert("RGB")
    file = io.BytesIO()
    noise.save(file, "PNG")
    assert len(file.getvalue()) > 10 * MB
    library.upload(file.getvalue())
    command = Command(website.app, website.owner)
    with socket.create_connection(("127.0.0.1", website.port)) as connection:
        headers = "".join(f"{name}: {value}\r\n" for name, value in command.headers.items())
        request = f"POST /api/helper/photos HTTP/1.1\r\nHost: 127.0.0.1\r\n{headers}\r\n"
        connection.sendall(request.encode())
        assert connection.recv(100).startswith(b"HTTP/1.1 200")
        assert library.count("leases") == 1
    wait_until(lambda: library.count("leases") == 0)
    assert list(library.jobs().values()) == [("waiting", 0, None)]


def test_a_photo_that_kills_the_worker_does_not_stop_the_others(
    website: Website, library: Library, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(helpers, "RETRY_AFTER", 0)
    library.add("deadly.png", picture(BLACK))
    fill(library, 4)
    helper = website.helper()
    helper.run()
    assert helper.problem is None
    jobs = library.jobs()
    assert jobs.pop("deadly.png") == ("skipped", 3, SkipReason.FAILED.value)
    assert set(jobs.values()) == {("done", 0, None)}


def test_the_command_goes_on_after_a_restart_and_a_new_login(website: Website, library: Library):
    fill(library, 30)
    website.set_worker(0.2)
    helper = website.helper()
    thread = in_background(helper.run)
    wait_until(lambda: library.count("photos") >= 4)
    website.stop()
    time.sleep(1)
    library.run("UPDATE helper_logins SET expires_at = now()")
    assert thread.is_alive()
    website.start()
    thread.join(40)
    assert helper.problem is None and helper.finished.is_set()
    assert library.count("photos") == 30
    assert "The login has ended. Please allow this computer again." in website.said
    assert sum(line.startswith("Code: ") for line in website.said) == 2


def test_the_command_explains_what_does_not_work(website: Website, monkeypatch: pytest.MonkeyPatch):
    def problem() -> str:
        with pytest.raises(Hopeless) as found:
            website.helper().face.check()
        return str(found.value)

    with monkeypatch.context() as patch:
        patch.setattr("face.helper_connection.this_version", lambda: "another")
        assert "another version of Face" in problem()
    port, website.port = website.port, 1
    assert "no answer" in problem()
    website.port = port


@pytest.mark.parametrize(
    "address",
    [
        "",
        "face.example.com",
        "http://face.example.com",
        "http://127.0.0.1.example.com",
        "ftp://127.0.0.1",
        "https://someone@face.example.com",
        "https://face.example.com/path",
        "https://face.example.com:x",
    ],
)
def test_photos_never_travel_without_https(address: str):
    with pytest.raises(Hopeless):
        Address.read(address)


def test_a_wrong_certificate_ends_it(tmp_path: Path):
    subprocess.run(
        [
            *("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1"),
            *("-keyout", "key.pem", "-out", "cert.pem", "-subj", "/CN=localhost"),
        ],
        cwd=tmp_path,
        check=True,
        capture_output=True,
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(tmp_path / "cert.pem", tmp_path / "key.pem")
    listening = socket.create_server(("127.0.0.1", 0))

    def answer() -> None:
        with listening.accept()[0] as connection, contextlib.suppress(OSError):
            context.wrap_socket(connection, server_side=True)

    in_background(answer)
    address = Address.read(f"https://localhost:{listening.getsockname()[1]}/")
    with pytest.raises(Hopeless, match="certificate"):
        Face(address, print, threading.Event()).check()
    listening.close()


def test_the_real_address_never_leads_elsewhere():
    """`--reach` is only for trying it on the same computer."""
    face = Face(Address.read("https://face.example.com"), print, threading.Event(), "other")
    connection = face.connect(1)
    assert isinstance(connection, http.client.HTTPSConnection)
    assert connection.host == "face.example.com"


def test_the_work_fits_the_memory():
    """Of a Mac with 10 cores, whose Docker has 8 GB, 4 GB or almost nothing."""
    large, small, tiny = (Plan.make(10, free * MB, None) for free in (7000, 3000, 300))
    assert large.workers >= 6 and small.workers in range(2, 5) and tiny.workers == 1
    for plan, free in ((large, 7000), (small, 3000)):
        idle = plan.workers * scan_helper.IDLE
        assert idle + plan.for_downloads + plan.for_photos <= 0.76 * free * MB
    assert Plan.make(10, 7000 * MB, 2).workers == 2


def test_a_large_photo_gets_its_turn():
    room = Room(10, threading.Event())
    order: list[str] = []
    room.take(6)

    def take(name: str, amount: int) -> None:
        room.take(amount)
        order.append(name)

    large = in_background(lambda: take("large", 100))
    wait_until(lambda: len(room.queue) == 1)
    small = in_background(lambda: take("small", 1))
    wait_until(lambda: len(room.queue) == 2)
    assert order == [], "the small one waits behind the large one"
    room.give_back(6)
    large.join(5)
    room.give_back(10)
    small.join(5)
    assert order == ["large", "small"]


def test_the_pace_is_that_of_the_last_minutes(monkeypatch: pytest.MonkeyPatch):
    now = 1000.0
    monkeypatch.setattr(time, "monotonic", lambda: now)
    pace = Pace()
    for _ in range(100):
        pace.a_minute()
        now += 5
        pace.done += 10
    assert pace.a_minute() == 120
