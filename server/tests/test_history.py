"""U8: who named or corrected a face, and undoing it. Also two people working at once."""

from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from conftest import settings_for
from family import join, make_owner
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from test_matching import RULES, Album, like, only

from face import matching
from face.app import create_app


@pytest.fixture
def album(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Album:
    monkeypatch.setattr(matching, "RULES", RULES)
    return Album(engine)


@pytest.fixture
def app(album: Album) -> FastAPI:
    return create_app(settings_for(album.engine.url.render_as_string(hide_password=False)))


@pytest.fixture
def owner(app: FastAPI) -> TestClient:
    return make_owner(app)


@pytest.fixture
def eve(app: FastAPI, owner: TestClient) -> TestClient:
    return join(app, owner, "Eve")[1]


def look(client: TestClient, face: int) -> dict[str, Any]:
    answer = client.get(f"/api/faces/{face}/history")
    assert answer.status_code == 200
    return answer.json()


def short(client: TestClient, face: int) -> list[tuple[str | None, set[str], bool, bool]]:
    """Who said what, whether it was undone, and whether it counts."""
    return [
        (
            action["by"],
            {f"{said['answer']} {said['person']['name']}" for said in action["said"]},
            action["undone"] is not None,
            action["counts"],
        )
        for action in look(client, face)["actions"]
    ]


def move(client: TestClient, face: int, person: int) -> None:
    answer = client.post(f"/api/people/{person}/faces", json={"faces": [face]})
    assert answer.status_code == 200


def take_away(client: TestClient, face: int, person: int) -> None:
    answer = client.post(f"/api/people/{person}/faces/remove", json={"faces": [face]})
    assert answer.status_code == 200


def undo(client: TestClient, face: int, number: int = 0, expected: int = 200) -> Any:
    """Undoes an action. The newest is number 0."""
    answers = [said["answer_id"] for said in look(client, face)["actions"][number]["said"]]
    answer = client.post(f"/api/faces/{face}/history/undo", json={"answers": answers})
    assert answer.status_code == expected
    return answer.json()


def test_without_answers_the_history_is_empty(album: Album, owner: TestClient):
    anna = album.person("Anna", only(0))
    [face] = album.scan(only(0))
    assert look(owner, face) == {
        "person": {"id": anna, "name": "Anna"},
        "confirmed": False,
        "actions": [],
    }
    assert owner.get("/api/faces/999/history").status_code == 404


def test_a_move_is_one_action_and_is_undone_as_one(
    album: Album, owner: TestClient, eve: TestClient
):
    anna, tom = album.person("Anna", only(0)), album.person("Tom", only(5))
    [face] = album.scan(only(0))
    move(eve, face, anna)
    move(owner, face, tom)
    assert short(eve, face) == [
        ("Owner", {"yes Tom", "no Anna"}, False, True),
        ("Eve", {"yes Anna"}, False, False),
    ]
    found = look(eve, face)
    assert (found["person"]["name"], found["confirmed"]) == ("Tom", True)
    assert [(one["by_you"], one["may_undo"]) for one in found["actions"]] == [
        (False, False),
        (True, True),
    ]

    after = undo(owner, face)
    assert (after["person"]["id"], after["confirmed"]) == (anna, True), "what Eve said counts again"
    assert short(owner, face) == [
        ("Owner", {"yes Tom", "no Anna"}, True, False),
        ("Eve", {"yes Anna"}, False, True),
    ]
    undone = after["actions"][0]["undone"]
    assert (undone["by"], undone["by_you"], after["actions"][0]["may_undo"]) == (
        "Owner",
        True,
        False,
    )
    assert album.ask("SELECT count(*) FROM answers WHERE face_id = :f", f=face) == [(3,)]


def test_the_owner_undoes_an_old_answer_of_someone_else(
    album: Album, owner: TestClient, eve: TestClient
):
    """One in the middle of a chain. The newer answer still counts."""
    anna = album.person("Anna", only(0))
    [face] = album.scan(like(0.65))
    take_away(eve, face, anna)
    move(eve, face, anna)
    take_away(owner, face, anna)
    after = undo(owner, face, 1)
    assert after["person"] is None
    assert [one["undone"] is not None for one in after["actions"]] == [False, True, False]
    undo(owner, face, 0)
    assert album.question(face) is None, "the first no counts again, and not the undone yes"
    undo(owner, face, 2)
    assert album.question(face) == anna, "nobody has said anything any more"


def test_family_members_undo_only_what_they_said(album: Album, owner: TestClient, eve: TestClient):
    anna = album.person("Anna", only(0))
    [face] = album.scan(like(0.65))
    move(owner, face, anna)
    undo(eve, face, expected=403)
    [action] = look(eve, face)["actions"]
    address = f"/api/questions/answers/{action['said'][0]['answer_id']}/undo"
    assert eve.post(address, json={}).status_code == 403
    assert album.who(face) == anna
    take_away(eve, face, anna)
    assert undo(eve, face)["person"]["id"] == anna
    assert owner.post(address, json={}).status_code == 200


def test_all_or_nothing_is_undone(album: Album, owner: TestClient, eve: TestClient):
    anna = album.person("Anna", only(0))
    [face], [other] = album.scan(like(0.65)), album.scan(like(0.65, 0, 2))
    move(eve, face, anna)
    move(owner, face, anna)  # changes nothing, because it is confirmed already
    take_away(owner, face, anna)
    ids = [one["said"][0]["answer_id"] for one in look(eve, face)["actions"]]
    address = f"/api/faces/{face}/history/undo"
    assert eve.post(address, json={"answers": ids}).status_code == 403
    assert owner.post(address, json={"answers": [*ids, 999]}).status_code == 404
    wrong_face = f"/api/faces/{other}/history/undo"
    assert owner.post(wrong_face, json={"answers": ids}).status_code == 404
    assert album.ask("SELECT * FROM undone_answers") == []
    assert owner.post(address, json={"answers": []}).status_code == 422


def test_merging_keeps_who_said_it_and_when(album: Album, owner: TestClient, eve: TestClient):
    """The copy of an old answer is the newest one, although its time is older."""
    anna, ania = album.person("Anna", only(0)), album.person("Ania", only(5))
    [face] = album.scan(only(9))
    move(eve, face, ania)
    said_at = look(owner, face)["actions"][0]["at"]
    take_away(owner, face, anna)
    assert owner.post(f"/api/people/{anna}/merge", json={"others": [ania]}).status_code == 200
    assert short(owner, face) == [
        ("Eve", {"yes Anna"}, False, True),
        ("Owner", {"no Anna"}, False, False),
    ]
    found = look(eve, face)
    assert (found["actions"][0]["at"], found["actions"][0]["may_undo"]) == (said_at, True)
    assert undo(eve, face)["person"] is None
    assert short(owner, face)[1] == ("Owner", {"no Anna"}, False, True)


def test_answers_of_removed_accounts_stay_without_a_name(
    app: FastAPI, album: Album, owner: TestClient, eve: TestClient
):
    number, tom = join(app, owner, "Tom")
    anna = album.person("Anna", only(0))
    [face] = album.scan(like(0.65))
    take_away(tom, face, anna)
    undo(tom, face)
    move(tom, face, anna)
    owner.delete(f"/api/accounts/{number}")
    found = look(eve, face)
    assert found["person"]["id"] == anna
    assert [(one["by"], one["by_you"], one["may_undo"]) for one in found["actions"]] == [
        (None, False, False),
        (None, False, False),
    ]
    assert found["actions"][1]["undone"]["by"] is None
    undo(eve, face, expected=403)
    assert undo(owner, face)["person"] is None


def test_naming_a_group_is_in_the_history_of_each_face(
    album: Album, owner: TestClient, eve: TestClient
):
    [one], [two] = album.scan(only(0)), album.scan(only(0))
    group = album.who(one)
    assert eve.put(f"/api/people/{group}/name", json={"name": "Anna"}).status_code == 200
    for face in (one, two):
        assert short(owner, face) == [("Eve", {"yes Anna"}, False, True)]
    undo(owner, one)
    assert short(owner, two) == [("Eve", {"yes Anna"}, False, True)], "only this face"


def test_when_two_people_answer_at_once_the_newest_wins(
    album: Album, owner: TestClient, eve: TestClient
):
    """Nothing gets lost, everyone sees the same, and it lasts."""
    anna = album.person("Anna", only(0))
    for number in range(5):
        [face] = album.scan(like(0.65, 0, number + 1))

        def answer(given: tuple[TestClient, str], face: int = face) -> int:
            client, kind = given
            body = {"face_id": face, "person_id": anna, "answer": kind}
            found = client.post("/api/questions/answers", json=body)
            assert found.status_code == 200
            return found.json()["answer_id"]

        with ThreadPoolExecutor(2) as pool:
            yes, no = pool.map(answer, [(owner, "yes"), (eve, "no")])
        assert album.who(face) == (anna if yes > no else None)
        actions = look(owner, face)["actions"]
        assert [one["counts"] for one in actions] == [True, False]
        assert actions[0]["by"] == ("Owner" if yes > no else "Eve")
        assert look(eve, face)["person"] == look(owner, face)["person"]
        assert owner.get("/api/questions").json() == eve.get("/api/questions").json()
    before = album.people_and_questions()
    album.rebuild()
    assert album.people_and_questions() == before
