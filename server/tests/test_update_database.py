"""R4: updating to a new version never loses data."""

import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from alembic.script import ScriptDirectory
from conftest import Databases
from sqlalchemy import Connection, Engine, inspect, text
from sqlalchemy.exc import ProgrammingError

from face import update_database
from face.tables import Table
from face.update_database import alembic_config, update

SAMPLES = Path(__file__).parent / "samples"
VERSIONS = [
    script.revision
    for script in reversed(list(ScriptDirectory.from_config(alembic_config()).walk_revisions()))
]


def shape(engine: Engine) -> list[str]:
    """Every column, constraint and index, as Postgres describes them."""
    questions = [
        "SELECT table_name || '.' || column_name || ' ' || udt_name || ' ' || is_nullable || ' '"
        " || coalesce(column_default, '') || is_identity"
        " FROM information_schema.columns WHERE table_schema = 'public'",
        "SELECT conrelid::regclass || ' ' || conname || ' ' || pg_get_constraintdef(oid)"
        " FROM pg_constraint WHERE connamespace = 'public'::regnamespace",
        "SELECT indexdef FROM pg_indexes WHERE schemaname = 'public'",
    ]
    with engine.connect() as connection:
        rows = [row for question in questions for row in connection.scalars(text(question))]
    return sorted(row for row in rows if "alembic_version" not in row)


def contents(engine: Engine) -> dict[str, list[dict[str, object]]]:
    with engine.connect() as connection:
        return {
            name: [
                dict(row)
                for row in connection.execute(text(f"SELECT * FROM {name} ORDER BY 1")).mappings()
            ]
            for name in inspect(connection).get_table_names()
            if name != "alembic_version"
        }


def load(engine: Engine, sample: Path) -> None:
    with engine.begin() as connection:
        connection.exec_driver_sql(sample.read_text())


def test_an_empty_database_gets_the_tables_the_code_expects(
    empty_database: Engine, databases: Databases
):
    update(empty_database)
    expected = databases.create()
    with expected.begin() as connection:
        connection.execute(text("CREATE EXTENSION vector"))
        Table.metadata.create_all(connection)
    assert shape(empty_database) == shape(expected)


@pytest.mark.parametrize("version", VERSIONS)
def test_updating_from_any_version_keeps_all_data(empty_database: Engine, version: str):
    update(empty_database, to=version)
    load(empty_database, SAMPLES / f"{version}.sql")
    before = contents(empty_database)
    assert all(before.values()), "the sample needs a row in every table"

    update(empty_database)

    after = contents(empty_database)
    for table, rows in before.items():
        assert len(after[table]) == len(rows)
        for old, new in zip(rows, after[table], strict=True):
            assert {column: new[column] for column in old} == old


def test_movies_that_were_unsupported_wait_again(empty_database: Engine):
    """Except those whose name is not proper text. Nobody can open these."""
    names = ("a.MOV", "b/c.mp4", "d.m4v", "e.avi", "mov", "broken\ufffd.mov")
    update(empty_database, to="0015")
    with empty_database.begin() as connection:
        connection.execute(text("INSERT INTO sources (kind, name) VALUES ('folder', 'photos')"))
        for name in names:
            connection.execute(
                text(
                    "WITH file AS (INSERT INTO photo_files (source_id, path, size, modified_ns)"
                    " SELECT id, :path, 1, 1 FROM sources RETURNING id) INSERT INTO scan_jobs"
                    " (photo_file_id, state, reason, attempts)"
                    " SELECT id, 'skipped', 'unsupported', 1 FROM file"
                ),
                {"path": name},
            )
    update(empty_database)
    with empty_database.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT path, reason, attempts FROM photo_files"
                " JOIN scan_jobs ON photo_file_id = photo_files.id WHERE state = 'waiting'"
            )
        )
        waiting = {tuple(row) for row in rows}
    assert waiting == {(name, None, 0) for name in names[:3]}


def test_updating_twice_changes_nothing(engine: Engine):
    load(engine, SAMPLES / f"{VERSIONS[-1]}.sql")
    before = (shape(engine), contents(engine))
    update(engine)
    assert (shape(engine), contents(engine)) == before


def test_a_failed_update_changes_nothing(empty_database: Engine, monkeypatch: pytest.MonkeyPatch):
    apply = update_database.command.upgrade

    def fail_at_the_end(config: update_database.Config, to: str) -> None:
        apply(config, to)
        connection: Connection = config.attributes["connection"]
        connection.execute(text("SELECT * FROM no_such_table"))

    monkeypatch.setattr(update_database.command, "upgrade", fail_at_the_end)
    with pytest.raises(ProgrammingError):
        update(empty_database)
    assert shape(empty_database) == []


def use_database(monkeypatch: pytest.MonkeyPatch, engine: Engine) -> None:
    def connect(_settings: object) -> Engine:
        return engine

    monkeypatch.setenv("FACE_DATABASE_URL", "postgresql+psycopg://unused")
    monkeypatch.setattr("sys.argv", ["face-update-database"])
    monkeypatch.setattr(update_database.database, "connect", connect)


def count_towns(engine: Engine) -> int:
    with engine.connect() as connection:
        return connection.execute(text("SELECT count(*) FROM places")).scalar_one()


def test_the_update_step_also_loads_the_list_of_towns(
    empty_database: Engine, monkeypatch: pytest.MonkeyPatch
):
    use_database(monkeypatch, empty_database)
    update_database.main()
    assert count_towns(empty_database) > 200_000


def test_two_updates_at_once_wait_for_each_other(
    empty_database: Engine, monkeypatch: pytest.MonkeyPatch
):
    """On Kubernetes, the server and the scanner both start with this step."""
    use_database(monkeypatch, empty_database)
    working: list[int] = []
    most: list[int] = []
    real = update_database.update

    def watched(engine: Engine) -> None:
        working.append(1)
        most.append(len(working))
        time.sleep(0.3)  # long enough for the other one to arrive
        real(engine)
        working.pop()

    monkeypatch.setattr(update_database, "update", watched)
    with ThreadPoolExecutor(2) as pool:
        for done in [pool.submit(update_database.main) for _ in range(2)]:
            done.result()
    assert most == [1, 1]
    assert count_towns(empty_database) > 200_000
    with update_database.one_at_a_time(empty_database):  # the lock is free again
        pass
