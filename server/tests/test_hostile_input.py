"""Numbers and texts that no browser of ours sends must be refused, and never break anything."""

import re
from pathlib import Path
from typing import Any

import pytest
from conftest import settings_for
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from test_login import api_routes

from face.app import create_app


@pytest.fixture
def app(engine: Engine, tmp_path: Path) -> FastAPI:
    settings = settings_for(engine.url.render_as_string(hide_password=False))
    return create_app(settings.model_copy(update={"storage_dir": tmp_path, "models_dir": tmp_path}))


@pytest.fixture
def owner(app: FastAPI) -> TestClient:
    client = TestClient(app)
    client.post("/api/setup", json={"name": "Owner", "password": "a long password"})
    return client


@pytest.mark.parametrize("number", [2**63 - 1, 2**63, 10**30, -(10**30), 0])
def test_no_number_in_an_address_breaks_a_route(app: FastAPI, owner: TestClient, number: int):
    """Tries it everywhere, so that a new route is covered too."""
    asked = 0
    for route in api_routes(app.routes):
        address = re.sub(r"\{[^}]+\}", str(number), route.path)
        names = [parameter.alias for parameter in route.dependant.query_params]
        for method in route.methods - {"POST", "PUT"} if route.methods else ():
            for options in [{}, *({name: str(number)} for name in names)]:
                assert owner.request(method, address, params=options).status_code < 500, address
                asked += 1
    assert asked > 30


@pytest.mark.parametrize("number", [2**63 - 1, 2**63, 10**30, -(10**30), 0])
@pytest.mark.parametrize(
    ("address", "body"),
    [
        ("/api/questions/answers", {"face_id": None, "person_id": 1, "answer": "yes"}),
        ("/api/questions/answers", {"face_id": 1, "person_id": None, "answer": "yes"}),
        ("/api/questions/answers", {"face_id": 1, "person_id": 1, "answer": "yes", "first": None}),
        ("/api/questions/answers/NUMBER/undo", {}),
        ("/api/questions/answers/1/undo", {"first": None}),
        ("/api/people", {"faces": [None]}),
        ("/api/people/hide", {"people": [None], "hidden": True}),
        ("/api/people/NUMBER/merge", {"others": [None]}),
        ("/api/people/NUMBER/faces", {"faces": [None]}),
        ("/api/people/1/faces", {"faces": [1], "instead_of": None}),
        ("/api/faces/undo", {"answers": [None]}),
        ("/api/people/NUMBER/faces/remove", {"faces": [None]}),
        ("/api/folder/remove", {"ids": [None]}),
        ("/api/accounts/NUMBER/password", {"password": "a long password"}),
        ("/api/faces/NUMBER/history/undo", {"answers": [1]}),
        ("/api/faces/1/history/undo", {"answers": [None]}),
    ],
)
def test_no_number_in_a_body_breaks_a_route(
    owner: TestClient, address: str, body: dict[str, Any], number: int
):
    def fill(value: object) -> object:
        return number if value is None else [number] if value == [None] else value

    filled = {name: fill(value) for name, value in body.items()}
    answer = owner.post(address.replace("NUMBER", str(number)), json=filled)
    # Removing photos that do not exist removes nothing, and that is no mistake.
    allowed = {200, 404, 422} if address == "/api/folder/remove" else {404, 422}
    assert answer.status_code in allowed
