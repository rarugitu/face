from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from face.app import create_app
from face.settings import Settings


@pytest.fixture
def web(tmp_path: Path, settings_without_database: Settings) -> TestClient:
    (tmp_path / "index.html").write_text("the page")
    (tmp_path / "script.js").write_text("the script")
    return TestClient(
        create_app(settings_without_database.model_copy(update={"web_dir": tmp_path}))
    )


def test_healthy_with_a_database(settings: Settings):
    response = TestClient(create_app(settings)).get("/api/health")
    assert (response.status_code, response.json()) == (200, {"status": "ok"})


def test_not_healthy_without_a_database(settings_without_database: Settings):
    response = TestClient(create_app(settings_without_database)).get("/api/health")
    assert response.status_code == 503
    assert response.json() == {"status": "database unavailable"}


@pytest.mark.parametrize("address", ["/", "/people", "/people/12"])
def test_page_addresses_open_the_web_interface(web: TestClient, address: str):
    response = web.get(address)
    assert (response.status_code, response.text) == (200, "the page")


def test_files_of_the_web_interface_are_served(web: TestClient):
    assert web.get("/script.js").text == "the script"


@pytest.mark.parametrize("address", ["/api/unknown", "/missing.js", "/../settings.py"])
def test_unknown_addresses_are_not_found(web: TestClient, address: str):
    assert web.get(address).status_code == 404


@pytest.mark.parametrize("address", ["/docs", "/redoc", "/openapi.json"])
def test_documentation_pages_are_off(settings_without_database: Settings, address: str):
    assert TestClient(create_app(settings_without_database)).get(address).status_code == 404


def test_the_password_does_not_show_up_when_settings_are_printed(
    settings_without_database: Settings,
):
    assert "secret@" not in repr(settings_without_database)
