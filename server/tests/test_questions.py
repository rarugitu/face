"""P4 and T16: the questions for the "Is this Anna?" screen, answering them and undoing that."""

from typing import Any

import pytest
from conftest import settings_for
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from test_matching import RULES, Album, like, only, turned

from face import matching
from face.app import create_app


@pytest.fixture
def album(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Album:
    monkeypatch.setattr(matching, "RULES", RULES)
    return Album(engine)


@pytest.fixture
def client(album: Album) -> TestClient:
    url = album.engine.url.render_as_string(hide_password=False)
    client = TestClient(create_app(settings_for(url)))
    owner = {"name": "Owner", "password": "a long password"}
    assert client.post("/api/setup", json=owner).status_code == 200
    return client


def look(client: TestClient, **options: int) -> dict[str, Any]:
    response = client.get("/api/questions", params=options)
    assert response.status_code == 200
    return response.json()


def answer(client: TestClient, face: int, person: int, kind: str, **more: int) -> dict[str, Any]:
    body = {"face_id": face, "person_id": person, "answer": kind, **more}
    response = client.post("/api/questions/answers", json=body)
    assert response.status_code == 200
    return response.json()


def undo(client: TestClient, answer_id: int, **more: int) -> dict[str, Any]:
    response = client.post(f"/api/questions/answers/{answer_id}/undo", json=more)
    assert response.status_code == 200
    return response.json()


def faces(found: dict[str, Any]) -> list[int]:
    return [question["face_id"] for question in found["questions"]]


def test_without_doubts_there_is_nothing_to_ask(client: TestClient):
    assert look(client) == {"open": 0, "questions": []}


def test_a_question_names_the_person_and_shows_the_most_similar_confirmed_faces(
    album: Album, client: TestClient
):
    anna = album.person("Anna", *[turned(angle) for angle in (-40, -30, 0, -20, -10)])
    confirmed = [row[0] for row in album.ask("SELECT face_id FROM face_people ORDER BY face_id")]
    album.scan(turned(5))  # added by the software, so nobody has confirmed it
    [face] = album.scan(turned(50))
    assert look(client) == {
        "open": 1,
        "questions": [
            {
                "face_id": face,
                "person": {"id": anna, "name": "Anna"},
                "examples": [confirmed[number] for number in (2, 4, 3, 1)],
            }
        ],
    }


def test_the_number_counts_all_questions_and_not_only_the_listed_ones(
    album: Album, client: TestClient
):
    album.person("Anna", only(0))
    asked = [album.scan(like(0.69 - number / 100, 0, number + 1))[0] for number in range(5)]
    assert look(client, limit=0) == {"open": 5, "questions": []}
    found = look(client, limit=2)
    assert (found["open"], faces(found)) == (5, asked[:2])
    assert faces(look(client, limit=2, first=asked[4])) == [asked[4], asked[0]]
    assert client.get("/api/questions", params={"limit": 51}).status_code == 422


@pytest.mark.parametrize("kind", ["yes", "no", "not sure"])
def test_an_answer_closes_the_question_and_undo_opens_it_again(
    album: Album, client: TestClient, kind: str
):
    anna = album.person("Anna", only(0))
    [one], [two] = album.scan(like(0.65)), album.scan(like(0.6, 0, 2))
    before = look(client)
    found = answer(client, one, anna, kind)
    assert (found["open"], faces(found)) == (1, [two])
    assert album.ask("SELECT answer, users.name FROM answers JOIN users ON users.id = user_id") == [
        (kind, "Owner")
    ]
    assert undo(client, found["answer_id"]) == before
    assert undo(client, found["answer_id"]) == before, "a second time changes nothing"
    assert look(client) == before
    assert album.ask("SELECT name FROM undone_answers JOIN users ON users.id = user_id") == [
        ("Owner",)
    ]


def test_an_answer_changes_the_questions_that_follow(album: Album, client: TestClient):
    """The "Done when" of T16: later matches take the answer into account."""
    anna = album.person("Anna", turned(0))
    [asked], [similar], [doubtful] = (album.scan(turned(angle)) for angle in (50, 80, 108))
    assert faces(look(client)) == [asked]
    found = answer(client, asked, anna, "yes")
    assert (album.who(similar), faces(found)) == (anna, [doubtful])
    [later] = album.scan(turned(47))
    assert album.who(later) == anna, "also for photos that are scanned later"
    found = undo(client, found["answer_id"])
    assert (album.who(similar), set(faces(found))) == (None, {asked, later})


def test_the_question_someone_is_looking_at_stays_first(album: Album, client: TestClient):
    anna = album.person("Anna", only(0))
    asked = [album.scan(like(0.69 - number / 100, 0, number + 1))[0] for number in range(4)]
    found = answer(client, asked[0], anna, "no", first=asked[2])
    assert faces(found) == [asked[2], asked[1], asked[3]]
    assert faces(undo(client, found["answer_id"], first=asked[3]))[0] == asked[3]
    found = answer(client, asked[3], anna, "no", first=asked[0])
    assert faces(undo(client, found["answer_id"]))[0] == asked[3], "what came back is the first"


def test_an_answer_counts_even_if_the_question_was_closed_meanwhile(
    album: Album, client: TestClient
):
    anna = album.person("Anna", only(0))
    [face] = album.scan(like(0.6))
    answer(client, face, anna, "no")
    assert answer(client, face, anna, "yes")["open"] == 0
    assert album.who(face) == anna


def test_what_is_gone_or_wrong_is_refused(album: Album, client: TestClient):
    anna = album.person("Anna", only(0))
    [face] = album.scan(like(0.6))
    body = {"face_id": face, "person_id": anna, "answer": "yes"}
    address = "/api/questions/answers"
    assert client.post(address, json={**body, "face_id": 999}).status_code == 404
    assert client.post(address, json={**body, "person_id": 999}).status_code == 404
    assert client.post(address, json={**body, "answer": "perhaps"}).status_code == 422
    assert client.post(f"{address}/999/undo", json={}).status_code == 404
    assert look(client)["open"] == 1


@pytest.mark.parametrize("kind", ["yes", "no", "not sure"])
def test_one_question_at_a_time_about_a_person_in_a_movie(
    album: Album, client: TestClient, kind: str
):
    """M6. The next one comes with the answer, and undoing brings the first one back."""
    anna = album.person("Anna", only(0))
    second, first = album.movie(like(0.55), like(0.65, 0, 2))
    before = look(client)
    assert (before["open"], faces(before)) == (1, [first])
    found = answer(client, first, anna, kind, first=second)
    assert (found["open"], faces(found)) == (1, [second])
    assert undo(client, found["answer_id"]) == before
