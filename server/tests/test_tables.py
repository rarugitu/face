"""Rules that the database itself enforces."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError


@pytest.fixture
def library(engine: Engine) -> Iterator[Connection]:
    """A database with the newest sample data."""
    newest = max((Path(__file__).parent / "samples").glob("*.sql"))
    with engine.connect() as connection:
        connection.exec_driver_sql(newest.read_text())
        yield connection


def count(connection: Connection, table: str) -> int:
    return connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()


@pytest.mark.parametrize(
    "forbidden",
    [
        "UPDATE answers SET answer = 'no' WHERE id = 1",
        "UPDATE answers SET person_id = 2 WHERE id = 1",
        "DELETE FROM faces WHERE id = 1",
        "DELETE FROM photos WHERE id = 1",
        "DELETE FROM people WHERE id = 1",
    ],
)
def test_answers_cannot_be_changed_or_lost_by_accident(library: Connection, forbidden: str):
    with pytest.raises(DBAPIError, match="answers"):
        library.execute(text(forbidden))


def test_an_answer_outlives_the_account_that_gave_it(library: Connection):
    library.execute(text("DELETE FROM users"))
    assert count(library, "answers") == 3
    assert count(library, "answers WHERE user_id IS NULL") == 3


def test_deleting_a_photo_on_purpose_removes_its_face_data(library: Connection):
    library.execute(text("DELETE FROM answers WHERE face_id IN (1, 2)"))
    library.execute(text("DELETE FROM photos WHERE id IN (1, 3, 4)"))
    for table in ("faces", "face_vectors", "face_people"):
        assert count(library, table) == 0
    assert count(library, "people") == 2
    assert count(library, "people WHERE main_face_id IS NOT NULL") == 0


def test_deleting_a_person_keeps_the_photos_and_faces(library: Connection):
    library.execute(text("DELETE FROM answers WHERE person_id = 1"))
    library.execute(text("DELETE FROM people WHERE id = 1"))
    assert (count(library, "photos"), count(library, "faces")) == (4, 4)


@pytest.mark.parametrize(
    "wrong",
    [
        "INSERT INTO users (name, iam_id, role) VALUES ('OWNER', 'x', 'family')",
        "INSERT INTO users (name, password_hash, role) VALUES ('Tom', 'x', 'admin')",
        "INSERT INTO users (name, password_hash, role) VALUES ('Tom', 'x', 'family')",
        "INSERT INTO users (name, iam_id, role) VALUES ('Tom', 'x', 'owner')",
        "INSERT INTO visitor_access (id, is_open) VALUES (2, true)",
        "INSERT INTO photos (content_hash, width, height) VALUES (sha256('one'), 1, 1)",
        "INSERT INTO photos (content_hash, width, height) VALUES ('short', 1, 1)",
        "UPDATE photos SET latitude = 50 WHERE id = 2",
        "UPDATE photos SET latitude = 91 WHERE id = 1",
        "INSERT INTO unfinished_deletions (content_hash) VALUES ('short')",
        "INSERT INTO photo_files (source_id, path, size, modified_ns)"
        " VALUES (1, 'summer/one.jpg', 1, 1)",
        'UPDATE faces SET "right" = 1.2 WHERE id = 1',
        "UPDATE people SET name = '' WHERE id = 1",
        "UPDATE scan_jobs SET state = 'skipped' WHERE id = 1",
    ],
)
def test_wrong_data_is_refused(library: Connection, wrong: str):
    with pytest.raises(DBAPIError, match="violates"):
        library.execute(text(wrong))
