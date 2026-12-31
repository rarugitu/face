"""An owner and family members, each with a browser of their own. For the tests of their rights."""

from typing import Any

import httpx2
from conftest import shared_iam
from fake_iam import FakeIam
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response

OWNER = {"name": "Owner", "password": "a long password"}


def make_owner(app: FastAPI) -> TestClient:
    client = TestClient(app)
    assert client.post("/api/setup", json=OWNER).status_code == 200
    return client


def someone(name: str, *roles: str) -> dict[str, Any]:
    return {"sub": f"id of {name}", "preferred_username": name, "roles": [*roles]}


def way_back(client: httpx2.Client, iam: FakeIam) -> str:
    """Goes to iam like a browser, and gives the address to which it sends the browser back."""
    there = client.get("/api/login/iam", follow_redirects=False)
    assert there.status_code == 303
    address = there.headers["location"]
    assert address.startswith(f"{iam.address}/authorize?"), address
    return httpx2.get(address, follow_redirects=False).headers["location"]


def come_back(client: httpx2.Client, address: str) -> Response:
    return client.get(address, follow_redirects=False)


def log_in(app: FastAPI, person: dict[str, Any], iam: FakeIam | None = None) -> TestClient:
    iam = iam or shared_iam()
    client = TestClient(app)
    iam.person = person
    answer = come_back(client, way_back(client, iam))
    assert (answer.status_code, answer.headers["location"]) == (303, "/")
    return client


def join(app: FastAPI, owner: TestClient, name: str) -> tuple[int, TestClient]:
    """The number of a new family member, and their browser."""
    client = log_in(app, someone(name, "family"))
    accounts = owner.get("/api/accounts").json()["accounts"]
    return next(one["id"] for one in accounts if one["name"] == name), client
