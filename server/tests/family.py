"""An owner and family members, each with a browser of their own. For the tests of their rights."""

from fastapi import FastAPI
from fastapi.testclient import TestClient

OWNER = {"name": "Owner", "password": "a long password"}
FIRST = "the first password"


def password_of(name: str) -> str:
    return f"the password of {name}"


def make_owner(app: FastAPI) -> TestClient:
    client = TestClient(app)
    assert client.post("/api/setup", json=OWNER).status_code == 200
    return client


def create(owner: TestClient, name: str) -> int:
    """An account that nobody has used yet."""
    answer = owner.post("/api/accounts", json={"name": name, "password": FIRST})
    assert answer.status_code == 201
    return answer.json()["id"]


def log_in(app: FastAPI, name: str, password: str) -> TestClient:
    client = TestClient(app)
    answer = client.post("/api/login", json={"name": name, "password": password})
    assert answer.status_code == 200
    return client


def join(app: FastAPI, owner: TestClient, name: str) -> tuple[int, TestClient]:
    """The number of a new family member, and the browser in which they have chosen a password."""
    number = create(owner, name)
    client = log_in(app, name, FIRST)
    assert client.post("/api/password", json={"new": password_of(name)}).status_code == 204
    return number, client
