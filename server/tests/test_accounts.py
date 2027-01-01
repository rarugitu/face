"""U4 to U7 and U10: family accounts and visitors, and who may do what."""

import re
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from conftest import settings_for
from family import join, make_owner
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session
from test_login import api_routes, is_logged_in
from test_update_database import SAMPLES, load
from test_uploads import picture, scan, stored_files, upload

from face.app import create_app
from face.database import wait_for_other_changes
from face.rights import RIGHTS, Who
from face.storage import Storage
from face.update_database import update


@pytest.fixture
def storage(tmp_path: Path) -> Storage:
    return Storage(tmp_path)


@pytest.fixture
def app(engine: Engine, storage: Storage) -> FastAPI:
    settings = settings_for(engine.url.render_as_string(hide_password=False))
    return create_app(settings.model_copy(update={"storage_dir": storage.root}))


@pytest.fixture
def owner(app: FastAPI) -> TestClient:
    return make_owner(app)


def ask(engine: Engine, question: str) -> list[tuple[object, ...]]:
    with engine.connect() as connection:
        return [tuple(row) for row in connection.execute(text(question))]


def names(owner: TestClient) -> list[str]:
    return [one["name"] for one in owner.get("/api/accounts").json()["accounts"]]


def meanwhile(engine: Engine, act: Callable[[], int], change: str) -> int:
    """Changes something while `act` has already passed the guard, but still waits for its turn."""
    with ThreadPoolExecutor(1) as pool:
        with Session(engine) as session, session.begin():
            wait_for_other_changes(session)
            answer = pool.submit(act)
            waiting = "SELECT count(*) FROM pg_locks WHERE NOT granted"
            for _ in range(500):
                if ask(engine, waiting) != [(0,)]:
                    break
                threading.Event().wait(0.01)
            else:
                raise TimeoutError
            session.execute(text(change))
        return answer.result(timeout=20)


# U7: a table of all routes says who may use them


def test_somebody_has_thought_about_every_route(app: FastAPI):
    """When this fails, add the new route to rights.py. Until then, only the owner can use it."""
    routes = {
        f"{method} {route.path}"
        for route in api_routes(app.routes)
        for method in route.methods or ()
    }
    assert routes == RIGHTS.keys()


def test_what_needs_the_owner():
    """Written down twice on purpose, because a slip in the table would open a route to everyone."""
    assert {route for route, who in RIGHTS.items() if who is Who.OWNER} == {
        "GET /api/accounts",
        "DELETE /api/accounts/{account_id}",
        "PUT /api/visitors",
        "POST /api/password",
        "GET /api/folder",
        "POST /api/folder/check",
        "POST /api/folder/remove",
        "POST /api/folder/forget",
        "GET /api/backup",
        "GET /api/space",
        "DELETE /api/people/{person_id}",
        "GET /api/helpers",
        "POST /api/helpers",
        "DELETE /api/helpers/{helper_id}",
    }
    assert {route for route, who in RIGHTS.items() if who is Who.HELPER} == {
        "POST /api/helper/photos",
        "PUT /api/helper/photos/{key}",
        "POST /api/helper/alive",
        "POST /api/helper/stop",
    }
    assert {route for route, who in RIGHTS.items() if who is Who.OWN} == {
        "DELETE /api/photos/{photo_id}/different/{said}",
        "DELETE /api/uploads/{file_id}",
        "POST /api/faces/undo",
        "POST /api/faces/{face_id}/history/undo",
        "POST /api/questions/answers/{answer_id}/undo",
    }


def address_of(route: str) -> tuple[str, str]:
    """Of something that does not exist, so that nothing changes."""
    method, path = route.split(" ")
    return method, re.sub(r"\{[^}]+\}", "999", path)


def test_the_guard_does_what_the_table_says(app: FastAPI, owner: TestClient):
    _, eve = join(app, owner, "Eve")
    for route, who in RIGHTS.items():
        if route == "POST /api/logout" or who is Who.ANYONE:
            continue

        def is_refused(client: TestClient, route: str = route) -> bool:
            answer = client.request(*address_of(route), json={})
            return answer.status_code == 403 and answer.json() == {"detail": "only for the owner"}

        assert not is_refused(owner), route
        assert is_refused(eve) == (who is Who.OWNER), route


def test_family_members_see_and_name_the_same_library(
    app: FastAPI, owner: TestClient, engine: Engine, storage: Storage
):
    """U5 and U6."""
    _, eve = join(app, owner, "Eve")
    upload(owner, picture())
    scan(engine, storage, picture())
    assert eve.get("/api/photos").json() == owner.get("/api/photos").json()
    assert eve.get("/api/photos/1/preview").content == b"preview"
    assert eve.post("/api/people", json={"faces": [1], "name": "Tom"}).status_code == 201
    assert owner.get("/api/people").json() == eve.get("/api/people").json()
    assert owner.get("/api/search?with=2").json() == eve.get("/api/search?with=2").json()
    assert "Tom" in [one["name"] for one in owner.get("/api/people").json()["people"]]


def test_moved_faces_are_undone_by_whoever_moved_them_or_the_owner(
    app: FastAPI, owner: TestClient, engine: Engine, storage: Storage
):
    """U6 and U7."""
    (_, eve), (_, tom) = join(app, owner, "Eve"), join(app, owner, "Tom")
    upload(owner, picture())
    scan(engine, storage, picture())
    for who in (eve, owner):
        new = eve.post("/api/people", json={"faces": [1], "name": "Zoe"}).json()
        undo = {"answers": new["answers"]}
        assert tom.post("/api/faces/undo", json=undo).status_code == 403
        assert tom.get("/api/faces/1").json()["person"]["name"] == "Zoe"
        assert eve.delete(f"/api/people/{new['id']}").status_code == 403
        assert who.post("/api/faces/undo", json=undo).status_code == 204
        assert "Zoe" not in [one["name"] for one in owner.get("/api/people").json()["people"]]


# U10: looking without a login


def let_visitors_look(owner: TestClient, may_look: bool = True) -> None:
    assert owner.put("/api/visitors", json={"may_look": may_look}).status_code == 204


def test_visitors_may_only_look_and_search():
    """Written down twice on purpose, like what needs the owner."""
    assert {route for route, who in RIGHTS.items() if who is Who.VISITOR} == {
        "GET /api/scan",
        "GET /api/photos",
        "GET /api/photos/{photo_id}",
        "GET /api/photos/{photo_id}/preview",
        "GET /api/photos/{photo_id}/stills/{at_ms}",
        "GET /api/photos/{photo_id}/neighbours",
        "GET /api/photos/{photo_id}/movie",
        "GET /api/photos/{photo_id}/full",
        "GET /api/photos/{photo_id}/original",
        "GET /api/photos/{photo_id}/original/state",
        "GET /api/search",
        "GET /api/search/choices",
        "GET /api/search/similar",
        "POST /api/search/similar",
        "POST /api/search/example",
        "GET /api/map",
        "GET /api/map/photos",
        "GET /api/map/places",
        "GET /api/people",
        "GET /api/people/{person_id}",
        "GET /api/people/{person_id}/faces",
        "GET /api/faces/{face_id}",
        "GET /api/faces/{face_id}/picture",
    }


def test_visitors_get_in_only_while_the_owner_allows_it(app: FastAPI, owner: TestClient):
    visitor = TestClient(app)

    def refused() -> set[str]:
        return {
            route
            for route, who in RIGHTS.items()
            if who is not Who.ANYONE
            and visitor.request(*address_of(route), json={}).status_code == 401
        }

    needs_login = {route for route, who in RIGHTS.items() if who is not Who.ANYONE}
    for_visitors = {route for route, who in RIGHTS.items() if who is Who.VISITOR}
    assert refused() == needs_login, "nobody gets in before the owner has said so"
    let_visitors_look(owner)
    state = visitor.get("/api/session").json()
    assert (state["account"], state["visitors_may_look"]) == (None, True)
    assert refused() == needs_login - for_visitors
    let_visitors_look(owner, may_look=False)
    assert refused() == needs_login


def test_visitors_see_the_same_library(
    app: FastAPI, owner: TestClient, engine: Engine, storage: Storage
):
    upload(owner, picture())
    scan(engine, storage, picture())
    owner.post("/api/people", json={"faces": [1], "name": "Tom"})
    let_visitors_look(owner)
    visitor = TestClient(app)
    before = ask(engine, "SELECT count(*) FROM answers")
    for address in (
        "photos",
        "photos/1",
        "people",
        "people/2/faces",
        "search?with=2",
        "map/places",
    ):
        answer = visitor.get(f"/api/{address}")
        assert answer.status_code == 200, address
        assert answer.json() == owner.get(f"/api/{address}").json(), address
    assert visitor.get("/api/photos/1/preview").content == b"preview"
    assert visitor.post("/api/people", json={"faces": [1], "name": "Zoe"}).status_code == 401
    assert upload(visitor, picture("blue")).status_code == 401
    assert ask(engine, "SELECT count(*) FROM answers") == before


def test_only_the_owner_lets_visitors_in(app: FastAPI, owner: TestClient):
    _, eve = join(app, owner, "Eve")
    for client in (eve, TestClient(app)):
        answer = client.put("/api/visitors", json={"may_look": True})
        assert answer.status_code in {401, 403}
    assert not owner.get("/api/session").json()["visitors_may_look"]


# U4: removing accounts


def test_removing_an_account_keeps_what_that_person_did(
    app: FastAPI, engine: Engine, owner: TestClient, storage: Storage
):
    number, eve = join(app, owner, "Eve")
    upload(eve, picture())
    scan(engine, storage, picture())
    assert eve.post("/api/people", json={"faces": [1], "name": "Tom"}).status_code == 201
    people = owner.get("/api/people").json()
    answers = "SELECT id, face_id, person_id, answer, answered_at FROM answers ORDER BY id"
    before = ask(engine, answers)

    assert owner.delete(f"/api/accounts/{number}").status_code == 204
    assert not is_logged_in(eve)
    assert eve.get("/api/people").status_code == 401
    assert owner.get("/api/people").json() == people
    assert ask(engine, answers) == before
    assert len(stored_files(storage)) == 2
    assert names(owner) == ["Owner"]
    assert owner.delete(f"/api/accounts/{number}").status_code == 404


def test_a_new_account_with_the_same_name_is_somebody_else(
    app: FastAPI, engine: Engine, owner: TestClient, storage: Storage
):
    number, eve = join(app, owner, "Eve")
    file_id = upload(eve, picture()).json()["id"]
    owner.delete(f"/api/accounts/{number}")
    _, other = join(app, owner, "Eve")
    assert other.delete(f"/api/uploads/{file_id}").status_code == 403


def test_the_owner_stays_the_owner(owner: TestClient, engine: Engine):
    [[number]] = ask(engine, "SELECT id FROM users")
    assert owner.delete(f"/api/accounts/{number}").status_code == 409
    assert is_logged_in(owner)


def test_whoever_is_removed_while_answering_is_just_logged_out(
    app: FastAPI, engine: Engine, owner: TestClient, storage: Storage
):
    _, eve = join(app, owner, "Eve")
    upload(owner, picture())
    scan(engine, storage, picture())
    body = {"face_id": 1, "person_id": 1, "answer": "no"}
    remove = "DELETE FROM users WHERE name = 'Eve'"

    def answer() -> int:
        return eve.post("/api/questions/answers", json=body).status_code

    assert meanwhile(engine, answer, remove) == 401
    assert ask(engine, "SELECT count(*) FROM answers") == [(1,)], "the one that was there"

    _, eve = join(app, owner, "Eve")

    def add() -> int:
        return upload(eve, picture("blue")).status_code

    assert meanwhile(engine, add, remove) == 401
    assert len(stored_files(storage)) == 2, "only the photo that was there"


# U6 and U7: deleting uploads


def test_family_members_delete_only_their_own_uploads(app: FastAPI, owner: TestClient):
    _, eve = join(app, owner, "Eve")
    theirs = upload(owner, picture("red")).json()["id"]
    own = upload(eve, picture("blue")).json()["id"]

    def may_delete(client: TestClient) -> dict[int, bool]:
        return {
            one["id"]: one["may_delete"] for one in client.get("/api/uploads").json()["uploads"]
        }

    assert may_delete(eve) == {theirs: False, own: True}
    assert may_delete(owner) == {theirs: True, own: True}
    assert eve.delete(f"/api/uploads/{theirs}").status_code == 403
    assert eve.delete("/api/uploads/999").status_code == 404
    assert len(may_delete(owner)) == 2
    assert eve.delete(f"/api/uploads/{own}").status_code == 204
    assert owner.delete(f"/api/uploads/{theirs}").status_code == 204


def test_a_photo_that_two_people_uploaded_needs_the_owner(
    app: FastAPI, engine: Engine, owner: TestClient, storage: Storage
):
    _, eve = join(app, owner, "Eve")
    number, tom = join(app, owner, "Tom")
    file_id = upload(eve, picture()).json()["id"]
    assert upload(eve, picture()).json()["already_there"]
    again = upload(tom, picture(), "other.jpg")
    assert again.json() == {"id": file_id, "already_there": True}
    for client in (eve, tom):
        assert client.delete(f"/api/uploads/{file_id}").status_code == 403
        assert not client.get("/api/uploads").json()["uploads"][0]["may_delete"]

    owner.delete(f"/api/accounts/{number}")
    assert eve.delete(f"/api/uploads/{file_id}").status_code == 403, "Tom's photos stay"
    assert len(stored_files(storage)) == 1
    assert owner.delete(f"/api/uploads/{file_id}").status_code == 204
    assert ask(engine, "SELECT count(*) FROM uploaders") == [(0,)]


def test_uploads_from_version_1_belong_to_the_owner(empty_database: Engine):
    update(empty_database, to="0008")
    load(empty_database, SAMPLES / "0008.sql")
    update(empty_database)
    assert ask(empty_database, "SELECT photo_file_id, user_id FROM uploaders") == [(3, 1)]
