import re
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from conftest import settings_for
from fastapi import APIRouter, FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from starlette.routing import Mount

from face.app import WebInterface, create_app
from face.login import COOKIE, FREE_ATTEMPTS, LONGEST_WAIT
from face.rights import OPEN_ROUTES

OWNER = {"name": "Owner", "password": "a long password"}
WRONG = {"name": "Owner", "password": "a wrong password"}
ACCOUNT = {"name": "Owner", "role": "owner"}
STATE = {"needs_setup": False, "account": None, "visitors_may_look": False}

NewVisitor = Callable[[], TestClient]


@pytest.fixture
def app(engine: Engine) -> FastAPI:
    return create_app(settings_for(engine.url.render_as_string(hide_password=False)))


@pytest.fixture
def visitor(app: FastAPI) -> NewVisitor:
    """Each one is a separate browser."""
    return lambda: TestClient(app)


@pytest.fixture
def owner(visitor: NewVisitor) -> TestClient:
    """A browser in which the owner has just made their account."""
    client = visitor()
    assert client.post("/api/setup", json=OWNER).status_code == 200
    return client


def is_logged_in(client: TestClient) -> bool:
    return client.get("/api/session").json()["account"] is not None


def run(engine: Engine, statement: str) -> None:
    with engine.begin() as connection:
        connection.execute(text(statement))


def post_at_once(app: FastAPI, address: str, bodies: list[dict[str, str]]) -> list[int]:
    """Sends all of them at the same moment, each from its own browser."""

    def post(body: dict[str, str]) -> int:
        return TestClient(app).post(address, json=body).status_code

    with ThreadPoolExecutor(len(bodies)) as pool:
        return sorted(pool.map(post, bodies))


# U1: everything needs a login


def api_routes(routes: Iterable[object]) -> Iterator[APIRoute]:
    """Fails on kinds of routes it does not know, because the guard may not cover them."""
    for route in routes:
        if isinstance(route, APIRoute):
            yield route
        elif isinstance(router := getattr(route, "original_router", None), APIRouter):
            yield from api_routes(router.routes)
        else:
            is_web_interface = isinstance(route, Mount) and isinstance(route.app, WebInterface)
            assert is_web_interface, f"{route} may be open to everyone"


def test_every_route_needs_a_login_except_the_listed_ones(engine: Engine, tmp_path: Path):
    settings = settings_for(engine.url.render_as_string(hide_password=False))
    app = create_app(settings.model_copy(update={"web_dir": tmp_path}))
    routes = list(api_routes(app.routes))
    assert {
        "/api/health",
        "/api/session",
        "/api/setup",
        "/api/login",
        "/api/login/iam",
        "/api/login/iam/back",
        "/api/helper/login",
        "/api/helper/login/token",
    } == OPEN_ROUTES
    assert {route.path for route in routes} > OPEN_ROUTES

    stranger = TestClient(app)
    for route in routes:
        if route.path not in OPEN_ROUTES:
            address = re.sub(r"\{[^}]+\}", "1", route.path)
            assert route.methods
            for method in route.methods:
                assert stranger.request(method, address).status_code == 401, f"{method} {address}"


def test_a_new_route_is_only_for_the_owner_without_doing_anything(
    app: FastAPI, engine: Engine, owner: TestClient
):
    app.add_api_route("/api/new", lambda: "private")
    assert owner.get("/api/new").json() == "private"
    assert TestClient(app).get("/api/new").status_code == 401
    run(engine, "UPDATE users SET role = 'family', password_hash = NULL, iam_id = '1'")
    assert owner.get("/api/new").status_code == 403


def test_made_up_and_expired_sessions_are_refused(
    engine: Engine, owner: TestClient, visitor: NewVisitor
):
    stranger = visitor()
    stranger.cookies.set(COOKIE, "made-up")
    assert not is_logged_in(stranger)
    assert is_logged_in(owner)
    run(engine, "UPDATE sessions SET expires_at = now()")
    assert not is_logged_in(owner)
    assert owner.post("/api/logout").status_code == 401


def test_scripts_cannot_read_the_cookie(visitor: NewVisitor):
    cookie = visitor().post("/api/setup", json=OWNER).headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "samesite=lax" in cookie
    assert "secure" not in cookie


def test_the_cookie_never_leaves_https(app: FastAPI):
    client = TestClient(app, base_url="https://face.test")
    assert "secure" in client.post("/api/setup", json=OWNER).headers["set-cookie"].lower()


@pytest.mark.parametrize("site", ["cross-site", "same-site"])
def test_other_websites_cannot_act_for_a_user(owner: TestClient, site: str):
    assert owner.post("/api/logout", headers={"Sec-Fetch-Site": site}).status_code == 403
    assert is_logged_in(owner)


def test_the_database_holds_no_passwords_or_tokens(engine: Engine, owner: TestClient):
    with engine.connect() as connection:
        stored = connection.execute(text("SELECT password_hash FROM users")).scalar_one()
        token_hash = connection.execute(text("SELECT token_hash FROM sessions")).scalar_one()
    assert stored.startswith("$argon2id$")
    assert OWNER["password"] not in stored
    assert owner.cookies[COOKIE].encode() not in token_hash


# U2: the first account is the owner


def test_the_first_account_is_the_owner_and_there_is_no_second(visitor: NewVisitor):
    client = visitor()

    def state(client: TestClient) -> dict[str, object]:
        said = client.get("/api/session").json()
        assert said.pop("iam").startswith("127.0.0.1:")
        return said

    assert state(client) == {**STATE, "needs_setup": True}
    assert client.post("/api/setup", json=OWNER).json() == ACCOUNT
    assert state(client) == {**STATE, "account": ACCOUNT}
    late = visitor()
    assert late.post("/api/setup", json={**OWNER, "name": "Other"}).status_code == 409
    assert state(late) == STATE


def test_two_visitors_at_the_same_moment_cannot_both_become_owner(app: FastAPI):
    bodies = [{**OWNER, "name": f"Owner {number}"} for number in range(4)]
    assert post_at_once(app, "/api/setup", bodies) == [200, 409, 409, 409]


@pytest.mark.parametrize(
    "wrong",
    [{"name": "  "}, {"name": "a\0b"}, {"password": "too short"}, {"password": "x" * 201}],
)
def test_unusable_names_and_passwords_are_refused(visitor: NewVisitor, wrong: dict[str, str]):
    assert visitor().post("/api/setup", json={**OWNER, **wrong}).status_code == 422


# U3: log in, log out and change the password


def test_logging_in_and_out(owner: TestClient, visitor: NewVisitor):
    client = visitor()
    answer = client.post("/api/login", json={**OWNER, "name": " OWNER "})
    assert (answer.status_code, answer.json()["name"]) == (200, "Owner")
    token = client.cookies[COOKIE]
    assert client.post("/api/logout").json() == {"next": None}
    assert COOKIE not in client.cookies

    client.cookies.set(COOKIE, token)
    assert not is_logged_in(client), "a copy of the cookie must be useless after logging out"
    assert is_logged_in(owner), "other browsers stay logged in"


def test_wrong_names_and_wrong_passwords_look_the_same(owner: TestClient, visitor: NewVisitor):
    client = visitor()
    wrong_password = client.post("/api/login", json=WRONG)
    wrong_name = client.post("/api/login", json={**OWNER, "name": "Nobody"})
    assert wrong_password.status_code == wrong_name.status_code == 401
    assert wrong_password.json() == wrong_name.json()
    assert not is_logged_in(client)


def test_changing_the_password(owner: TestClient, visitor: NewVisitor):
    other = visitor()
    other.post("/api/login", json=OWNER)
    new = "an even longer password"
    change = {"current": OWNER["password"], "new": new}

    assert owner.post("/api/password", json={**change, "current": "wrong"}).status_code == 403
    assert is_logged_in(other)
    assert owner.post("/api/password", json=change).status_code == 204

    assert is_logged_in(owner)
    assert not is_logged_in(other), "other browsers are logged out"
    assert other.post("/api/login", json=OWNER).status_code == 401
    assert other.post("/api/login", json={**OWNER, "password": new}).status_code == 200


# Slowing down failed logins


def fail_often(client: TestClient, times: int = FREE_ATTEMPTS) -> None:
    for _ in range(times):
        assert client.post("/api/login", json=WRONG).status_code == 401


def test_failed_logins_are_slowed_down_more_and_more(
    engine: Engine, owner: TestClient, visitor: NewVisitor
):
    client = visitor()
    fail_often(client)
    refused = client.post("/api/login", json=OWNER)
    assert refused.status_code == 429, "even the right password has to wait"
    assert 1 <= int(refused.headers["retry-after"]) <= 5

    run(engine, "UPDATE failed_logins SET last_at = now() - interval '6 seconds'")
    fail_often(client, times=1)
    assert 6 <= int(client.post("/api/login", json=OWNER).headers["retry-after"]) <= 10

    run(engine, "UPDATE failed_logins SET failures = 1000")
    wait = int(client.post("/api/login", json=OWNER).headers["retry-after"])
    assert LONGEST_WAIT - 10 <= wait <= LONGEST_WAIT

    run(engine, "UPDATE failed_logins SET last_at = now() - interval '1 hour'")
    assert client.post("/api/login", json=OWNER).status_code == 200
    fail_often(client)


def test_capitals_do_not_give_extra_attempts(owner: TestClient, visitor: NewVisitor):
    client = visitor()
    fail_often(client)
    assert client.post("/api/login", json={**WRONG, "name": "oWNER "}).status_code == 429


def test_many_attempts_at_once_are_slowed_down_too(app: FastAPI, owner: TestClient):
    codes = post_at_once(app, "/api/login", [WRONG] * (FREE_ATTEMPTS + 5))
    assert codes == [401] * FREE_ATTEMPTS + [429] * 5


def test_guessing_the_current_password_is_slowed_down(owner: TestClient):
    change = {"current": "a wrong password", "new": "an even longer password"}
    codes = [owner.post("/api/password", json=change).status_code for _ in range(6)]
    assert codes == [403] * FREE_ATTEMPTS + [429]


def test_old_failures_are_forgotten(engine: Engine, owner: TestClient, visitor: NewVisitor):
    client = visitor()
    fail_often(client)
    run(engine, "UPDATE failed_logins SET last_at = now() - interval '25 hours'")
    fail_often(client)
