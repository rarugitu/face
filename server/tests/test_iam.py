"""U9: everyone but the first account logs in through iam."""

import re
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx2
import pytest
from conftest import settings_for
from fake_iam import FakeIam, new_key
from family import come_back, log_in, make_owner, someone, way_back
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from test_login import OWNER, is_logged_in, run

from face.app import create_app
from face.iam import Iam
from face.login import COOKIE, VISIT_COOKIE

EVE = someone("eve", "family")


@pytest.fixture
def iam() -> Iterator[FakeIam]:
    iam = FakeIam()
    iam.start()
    yield iam
    iam.stop()


def make_app(engine: Engine, iam: FakeIam, **more: Any) -> FastAPI:
    settings = settings_for(engine.url.render_as_string(hide_password=False))
    return create_app(settings.model_copy(update={"iam_address": iam.address, **more}))


@pytest.fixture
def app(engine: Engine, iam: FakeIam) -> FastAPI:
    return make_app(engine, iam)


@pytest.fixture
def owner(app: FastAPI) -> TestClient:
    return make_owner(app)


def account(client: TestClient) -> dict[str, str] | None:
    return client.get("/api/session").json()["account"]


def problem(client: TestClient, address: str) -> str:
    """Comes back from iam, and gives what the login page is told."""
    answer = come_back(client, address)
    assert not is_logged_in(client)
    assert COOKIE not in client.cookies
    found = re.fullmatch(r"/login\?problem=(\w+)", answer.headers["location"])
    assert found
    return found[1]


# Who gets in


def test_a_family_member_gets_an_account_at_the_first_login(
    app: FastAPI, engine: Engine, iam: FakeIam, owner: TestClient
):
    eve = log_in(app, EVE, iam)
    assert account(eve) == {"name": "eve", "role": "family"}
    assert account(log_in(app, EVE, iam)) == account(eve)
    listed = owner.get("/api/accounts").json()["accounts"]
    assert [(one["name"], one["role"]) for one in listed] == [
        ("Owner", "owner"),
        ("eve", "family"),
    ]
    with engine.connect() as connection:
        question = "SELECT expires_at - now() < interval '7 days' FROM sessions ORDER BY user_id"
        assert connection.execute(text(question)).scalars().all() == [False, True, True]


@pytest.mark.parametrize("roles", [["owner"], ["family", "owner"]])
def test_the_owner_role_opens_the_first_account(
    app: FastAPI, iam: FakeIam, owner: TestClient, roles: list[str]
):
    client = log_in(app, someone("someone", *roles), iam)
    assert account(client) == {"name": "someone (Owner)", "role": "owner"}
    assert len(client.get("/api/accounts").json()["accounts"]) == 1
    assert TestClient(app).post("/api/login", json=OWNER).status_code == 200, "still works"


def test_the_owner_is_shown_with_the_name_from_iam(app: FastAPI, iam: FakeIam, owner: TestClient):
    eve = log_in(app, EVE, iam)
    log_in(app, someone("anna", "owner"), iam)
    # Everywhere, and also for logins from before.
    assert account(owner) == {"name": "anna (Owner)", "role": "owner"}
    listed = owner.get("/api/accounts").json()["accounts"]
    assert [one["name"] for one in listed] == ["anna (Owner)", "eve"]
    assert account(eve) == {"name": "eve", "role": "family"}, "only their name from iam"

    # The latest name counts, and the same name is not shown twice.
    log_in(app, someone("anna.new", "owner"), iam)
    assert account(owner) == {"name": "anna.new (Owner)", "role": "owner"}
    log_in(app, someone("owner", "owner"), iam)
    assert account(owner) == {"name": "Owner", "role": "owner"}


def test_the_password_still_belongs_to_the_first_name(
    app: FastAPI, iam: FakeIam, owner: TestClient
):
    log_in(app, someone("anna", "owner"), iam)
    for name in ("anna", "anna (Owner)"):
        answer = TestClient(app).post("/api/login", json={**OWNER, "name": name})
        assert answer.status_code == 401
    for _ in range(3):
        wrong = {"current": "wrong", "new": "another password"}
        assert owner.post("/api/password", json=wrong).status_code == 403
    change = {"current": OWNER["password"], "new": "another password"}
    assert owner.post("/api/password", json=change).status_code == 204
    # Counted for the first name, and forgotten again after the right password.
    for _ in range(4):
        assert TestClient(app).post("/api/login", json=OWNER).status_code == 401
    new = {**OWNER, "password": "another password"}
    assert TestClient(app).post("/api/login", json=new).status_code == 200


@pytest.mark.parametrize("roles", [[], ["admin"], "owner", None, [["owner"]]])
def test_without_a_role_nobody_gets_in(
    app: FastAPI, iam: FakeIam, owner: TestClient, roles: object
):
    iam.person = {**EVE, "roles": roles}
    client = TestClient(app)
    assert problem(client, way_back(client, iam)) == "no_role"
    assert len(owner.get("/api/accounts").json()["accounts"]) == 1


def test_nobody_gets_in_before_the_first_account_exists(app: FastAPI, iam: FakeIam):
    for role in ("owner", "family"):
        iam.person = someone("eve", role)
        client = TestClient(app)
        assert problem(client, way_back(client, iam)) == "failed"
    assert client.get("/api/session").json()["needs_setup"]


def test_the_same_name_does_not_make_the_same_person(app: FastAPI, iam: FakeIam, owner: TestClient):
    log_in(app, {**EVE, "preferred_username": "owner"}, iam)
    log_in(app, {**EVE, "sub": "another eve", "preferred_username": "owner"}, iam)
    listed = owner.get("/api/accounts").json()["accounts"]
    assert [one["name"] for one in listed] == ["Owner", "owner 2", "owner 3"]


def test_two_first_logins_at_once_make_one_account(app: FastAPI, iam: FakeIam, owner: TestClient):
    iam.person = EVE
    clients = [TestClient(app) for _ in range(4)]
    ways = [way_back(client, iam) for client in clients]
    with ThreadPoolExecutor(4) as pool:
        answers = list(pool.map(come_back, clients, ways))
    assert {answer.headers["location"] for answer in answers} == {"/"}
    assert len(owner.get("/api/accounts").json()["accounts"]) == 2


def test_family_members_have_no_password(app: FastAPI, iam: FakeIam, owner: TestClient):
    eve = log_in(app, EVE, iam)
    for password in ("", "None", "a long password"):
        body = {"name": "eve", "password": password}
        assert TestClient(app).post("/api/login", json=body).status_code == 401
    change = {"current": "", "new": "a long password"}
    assert eve.post("/api/password", json=change).status_code == 403


def test_a_removed_account_ends_its_logins(app: FastAPI, iam: FakeIam, owner: TestClient):
    eve = log_in(app, EVE, iam)
    [_, listed] = owner.get("/api/accounts").json()["accounts"]
    assert owner.delete(f"/api/accounts/{listed['id']}").status_code == 204
    assert not is_logged_in(eve)
    log_in(app, EVE, iam)
    [_, again] = owner.get("/api/accounts").json()["accounts"]
    assert again["id"] != listed["id"], "somebody new, as long as iam lets them in"


# What could be forged


@pytest.mark.parametrize(
    "claims",
    [
        {"iss": "https://iam.example.com"},
        {"aud": "another-app"},
        {"aud": None},
        {"exp": 1_000_000},
        {"exp": None},
        {"iat": None},
        {"nonce": "another"},
        {"nonce": None},
        {"sub": None},
        {"sub": ""},
        {"preferred_username": None},
        {"preferred_username": "a\nb"},
    ],
)
def test_a_note_that_is_not_for_this_login_is_refused(
    app: FastAPI, iam: FakeIam, owner: TestClient, claims: dict[str, object]
):
    iam.person, iam.claims = EVE, claims
    client = TestClient(app)
    assert problem(client, way_back(client, iam)) == "failed"
    assert len(owner.get("/api/accounts").json()["accounts"]) == 1


def test_a_note_signed_by_someone_else_is_refused(app: FastAPI, iam: FakeIam, owner: TestClient):
    iam.person, iam.signing_key = EVE, new_key()
    client = TestClient(app)
    assert problem(client, way_back(client, iam)) == "failed"


def test_iam_can_change_its_key(app: FastAPI, iam: FakeIam, owner: TestClient):
    log_in(app, EVE, iam)
    iam.key = iam.signing_key = new_key()
    iam.key_id = "second"
    log_in(app, EVE, iam)


@pytest.mark.parametrize(
    "change",
    [
        {"state": "another"},
        {"state": None},
        {"iss": "https://iam.example.com"},
        {"iss": None},
        {"code": None},
        {"code": "made-up"},
        {"code": None, "error": "invalid_request"},
    ],
)
def test_a_way_back_that_was_changed_is_refused(
    app: FastAPI, iam: FakeIam, owner: TestClient, change: dict[str, str | None]
):
    client = TestClient(app)
    way = urlsplit(way_back(client, iam))
    query = {name: values[0] for name, values in parse_qs(way.query).items()} | change
    query = urlencode({name: value for name, value in query.items() if value is not None})
    assert problem(client, f"{way.path}?{query}") == "failed"
    assert VISIT_COOKIE not in client.cookies


def test_a_way_back_works_once_and_only_in_the_same_browser(
    app: FastAPI, iam: FakeIam, owner: TestClient
):
    """Otherwise someone could log others in to their own account."""
    client, other = TestClient(app), TestClient(app)
    way = way_back(client, iam)
    assert problem(other, way) == "failed"
    assert come_back(client, way).headers["location"] == "/"
    client.post("/api/logout")
    assert problem(client, way) == "failed"


def test_scripts_cannot_read_the_cookies(engine: Engine, iam: FakeIam):
    app = make_app(engine, iam, address="https://face.test")
    make_owner(app)
    # As behind Traefik, which takes the HTTPS away.
    client = TestClient(app, base_url="http://face.test")
    there = client.get("/api/login/iam", follow_redirects=False)
    assert "redirect_uri=https%3A%2F%2Fface.test%2Fapi" in there.headers["location"]
    [cookie] = there.headers.get_list("set-cookie")
    back = httpx2.get(there.headers["location"], follow_redirects=False).headers["location"]
    # The client keeps a secure cookie to itself on http.
    answer = client.get(back, headers={"Cookie": cookie.split(";")[0]}, follow_redirects=False)
    assert answer.headers["location"] == "/"
    cookies = [cookie.lower(), *map(str.lower, answer.headers.get_list("set-cookie"))]
    for one in cookies[:2]:
        assert "httponly" in one
        assert "samesite=lax" in one
        assert "; secure" in one


# When iam has a problem


def test_iam_can_be_down(app: FastAPI, iam: FakeIam, owner: TestClient):
    client = TestClient(app)
    iam.is_down = True
    there = client.get("/api/login/iam", follow_redirects=False)
    assert there.headers["location"] == "/login?problem=unavailable"
    iam.is_down = False
    way = way_back(client, iam)
    iam.is_down = True
    assert problem(client, way) == "unavailable"
    assert TestClient(app).post("/api/login", json=OWNER).status_code == 200


@pytest.mark.parametrize(
    "wrong",
    [
        {"issuer": "https://iam.example.com"},
        {"token_endpoint": "http://127.0.0.1:1/token"},
        {"jwks_uri": None},
    ],
)
def test_codes_go_only_to_iam_itself(
    app: FastAPI, iam: FakeIam, owner: TestClient, wrong: dict[str, str | None]
):
    iam.discovery = wrong
    there = TestClient(app).get("/api/login/iam", follow_redirects=False)
    assert there.headers["location"] == "/login?problem=unavailable"


@pytest.mark.parametrize(
    "address",
    ["http://iam.example.com", "iam.example.com", "https://iam.example.com/x", "https://"],
)
def test_iam_needs_https(address: str):
    with pytest.raises(ValueError, match="FACE_IAM_ADDRESS"):
        Iam(address, "face")


def test_nothing_is_contacted_until_someone_logs_in(app: FastAPI, iam: FakeIam, owner: TestClient):
    owner.get("/api/session")
    owner.get("/api/people")
    owner.post("/api/logout")
    assert iam.asked == []


def test_without_iam_only_the_password_works(engine: Engine, iam: FakeIam):
    app = make_app(engine, iam, iam_address=None)
    owner = make_owner(app)
    assert owner.get("/api/session").json()["iam"] is None
    for address in ("/api/login/iam", "/api/login/iam/back"):
        assert TestClient(app).get(address).status_code == 404


# The address of the website, and logging out


def test_the_whole_way_uses_the_address_that_iam_knows(app: FastAPI, owner: TestClient):
    client = TestClient(app, base_url="http://localhost:8080")
    there = client.get("/api/login/iam", follow_redirects=False)
    assert there.headers["location"] == "http://127.0.0.1:8080/api/login/iam"
    assert VISIT_COOKIE not in client.cookies


def test_logging_out_also_ends_the_login_at_iam(
    app: FastAPI, engine: Engine, iam: FakeIam, owner: TestClient
):
    eve = log_in(app, EVE, iam)
    way = eve.post("/api/logout").json()["next"]
    assert not is_logged_in(eve)
    assert way.startswith(f"{iam.address}/logout?")
    after = httpx2.get(way, follow_redirects=False).headers["location"]
    assert after == "http://testserver/login"

    eve = log_in(app, EVE, iam)
    iam.is_down = True
    app = make_app(engine, iam)  # after a restart it does not know the addresses of iam
    again = TestClient(app, cookies=eve.cookies)
    assert again.post("/api/logout").json() == {"next": None}
    assert not is_logged_in(eve)


def test_a_login_through_iam_ends_after_a_week(
    app: FastAPI, engine: Engine, iam: FakeIam, owner: TestClient
):
    eve = log_in(app, EVE, iam)
    run(engine, "UPDATE sessions SET expires_at = expires_at - interval '7 days'")
    assert not is_logged_in(eve)
    assert is_logged_in(owner)
