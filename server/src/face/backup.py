"""Backs up the library, checks backups and restores them. deploy/backup.sh is what people run.

A backup is one tar file, written to the standard output and read from the standard input:

    about.json           what this is, and the version of its database. First, to refuse it quickly.
    database/<table>.gz  the rows of one table, in the text format of Postgres' COPY
    uploads/, previews/  as in the storage folder
    contents.json        the size and SHA-256 of all of them. Last, so half a file never has it.

"Backup" in docs/ARCHITECTURE.md explains the choices.
"""

import argparse
import contextlib
import errno
import gzip
import hashlib
import json
import logging
import os
import re
import shutil
import signal
import sys
import tarfile
import tempfile
import time
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from types import FrameType
from typing import IO, Any, BinaryIO, cast

import psycopg
from alembic.script import ScriptDirectory
from psycopg import sql
from pydantic import BaseModel, ValidationError
from sqlalchemy import Connection, Engine, insert, inspect, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from face import database
from face.database import wait_for_other_changes
from face.settings import Settings
from face.storage import Storage, find_storage
from face.tables import UnfinishedDeletion
from face.update_database import alembic_config, apply

log = logging.getLogger("face.backup")

FORMAT = "face-backup"
LAYOUT = 1  # raise it when older versions of this file can no longer read a backup
BLOCK = 1024 * 1024
MAX_JSON = 200 * BLOCK
BACKUP_LOCK = 7_302  # any fixed number that differs from folder.CHECK_LOCK

# Everyone logs in again after a restore. Otherwise it would bring back logins that were ended.
# Leases end after a few minutes.
# Unfinished deletions are about the disk of one computer. Visitors stay out until the owner lets
# them in again, because the library may be somewhere else now, where more people can reach it.
LEFT_OUT = {
    "alembic_version",
    "sessions",
    "helper_attempts",
    "helper_logins",
    "leases",
    "failed_logins",
    "unfinished_deletions",
    "visitor_access",
}

NAMES = re.compile(
    r"database/[a-z0-9_]+\.gz"
    r"|uploads/[0-9a-f]{64}/(?!\.{1,2}$)[^/\x00]+"
    r"|previews/[0-9a-f]{2}/[0-9a-f]{64}\.jpg"
)

FOREIGN = "This file is not a backup of Face."
DAMAGED = "This backup is damaged or incomplete."
NEWER = "This backup is from a newer version of Face. Update Face first."


class Refused(Exception):  # noqa: N818  # said to the user as it is
    pass


class Holdings(BaseModel):
    """How much a library holds. Only totals, because this ends up on screens and in logs."""

    accounts: int = 0
    photos: int = 0
    uploads: int = 0
    people: int = 0  # with a name
    answers: int = 0

    def __str__(self) -> str:
        return (
            f"photos: {self.photos}, uploads: {self.uploads}, people with a name: {self.people},"
            f" answers: {self.answers}, accounts: {self.accounts}"
        )

    def is_empty(self) -> bool:
        return not any(self.model_dump().values())


class About(BaseModel):
    format: str
    layout: int
    made_at: datetime
    database: str  # the last database change it contains
    holds: Holdings


class PackedFile(BaseModel):
    size: int
    sha256: str
    modified_ns: int


class PackedTable(BaseModel):
    name: str
    columns: list[str]
    rows: int


class Contents(BaseModel):
    files: dict[str, PackedFile]
    tables: list[PackedTable]  # in an order in which they can be filled
    sequences: dict[str, int]
    # Files that the library itself had lost. The backup is made anyway: the names are still there.
    missing: int
    damaged: int


# What is in a library


def list_tables(connection: Connection) -> dict[str, list[str]]:
    """All tables to back up with their columns. A table comes after those it refers to."""
    inspector = inspect(connection)
    tables = [name for name, _ in inspector.get_sorted_table_and_fkc_names() if name]
    return {
        table: [
            column["name"] for column in inspector.get_columns(table) if "computed" not in column
        ]
        for table in tables
        if table not in LEFT_OUT
    }


def holdings(connection: Connection, storage: Storage) -> Holdings:
    held = Holdings()
    # Counted on the disk, because uploads can outlive a lost database.
    if storage.uploads.is_dir():
        held.uploads = sum(1 for _ in storage.uploads.iterdir())
    if inspect(connection).has_table("answers"):
        for name, question in {
            "accounts": "SELECT count(*) FROM users",
            "photos": "SELECT count(*) FROM photos",
            "people": "SELECT count(*) FROM people WHERE name IS NOT NULL",
            "answers": "SELECT count(*) FROM answers",
        }.items():
            setattr(held, name, connection.scalar(text(question)))
    return held


def names_in_use(connection: Connection) -> list[str]:
    """The uploads and previews the database knows, as they are called in a backup.

    In plain SQL, to work with older versions.
    """
    if not inspect(connection).has_table("photo_files"):
        return []
    uploads = connection.scalars(
        text(
            "SELECT path FROM photo_files JOIN sources ON sources.id = source_id"
            " WHERE kind = 'uploads' ORDER BY photo_files.id"
        )
    )
    previews = connection.scalars(text("SELECT content_hash FROM photos ORDER BY id"))
    return [
        *(f"uploads/{path}" for path in uploads),
        *(f"previews/{digest[:2]}/{digest}.jpg" for digest in map(bytes.hex, previews)),
    ]


def files_in_use(connection: Connection, storage: Storage) -> set[Path]:
    return {storage.file(name) for name in names_in_use(connection)}


@contextmanager
def only_one(engine: Engine) -> Generator[None]:
    """Keeps a second backup or restore away. A crash releases the lock too."""
    # Without a transaction, which would stay open for as long as the backup takes.
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        connection.detach()  # closed in the end, and that releases the lock
        if not connection.scalar(text(f"SELECT pg_try_advisory_lock({BACKUP_LOCK})")):
            raise Refused("Another backup or restore is still running.")
        try:
            yield
        finally:
            # Postgres notices a closed connection only a moment later, and the next one may come
            # before that.
            with contextlib.suppress(SQLAlchemyError):
                connection.execute(text(f"SELECT pg_advisory_unlock({BACKUP_LOCK})"))


class Workspace:
    """A folder on each disk of the storage, only while a backup is made or restored."""

    def __init__(self, storage: Storage, name: str) -> None:
        self.storage = storage
        self.name = name
        self.folder = storage.root / name  # for everything but photos
        self.folders = {self.folder, storage.uploads_disk / name}

    def file(self, name: str) -> Path:
        return self.storage.file(name, self.name)

    def remove(self) -> None:
        for folder in self.folders:
            shutil.rmtree(folder, ignore_errors=True)

    def __enter__(self) -> Workspace:
        self.remove()
        for folder in self.folders:
            folder.mkdir(mode=0o700, parents=True)
        return self

    def __exit__(self, *_: object) -> None:
        self.remove()


BACKUP, RESTORING = "backup", "restoring"


def forget_interrupted(engine: Engine, storage: Storage) -> None:
    """Deletes what a killed backup or restore left, so that no deleted photo lives on there."""
    with contextlib.suppress(Refused), only_one(engine):
        for name in (BACKUP, RESTORING):
            Workspace(storage, name).remove()


def driver(connection: Connection) -> psycopg.Connection:
    return cast("psycopg.Connection", connection.connection.driver_connection)


# Making a backup


class Reader:
    """Calculates the hash of a file while something else reads it."""

    def __init__(self, file: IO[bytes]) -> None:
        self.file = file
        self.hash = hashlib.sha256()

    def read(self, size: int = -1) -> bytes:
        block = self.file.read(size)
        self.hash.update(block)
        return block


class Packer:
    def __init__(self, tar: tarfile.TarFile) -> None:
        self.tar = tar
        self.files: dict[str, PackedFile] = {}

    def add(self, name: str, file: IO[bytes]) -> str:
        """Adds a file, and gives its hash."""
        details = os.fstat(file.fileno())
        reader = Reader(file)
        self.add_as(name, details.st_size, details.st_mtime, reader)
        digest = reader.hash.hexdigest()
        self.files[name] = PackedFile(
            size=details.st_size, sha256=digest, modified_ns=details.st_mtime_ns
        )
        return digest

    def add_as(self, name: str, size: int, modified: float, file: Any) -> None:
        entry = tarfile.TarInfo(name)
        entry.size, entry.mtime, entry.mode = size, int(modified), 0o600
        self.tar.addfile(entry, file)

    def add_json(self, name: str, content: BaseModel, folder: Path) -> None:
        with tempfile.TemporaryFile(dir=folder) as file:
            file.write(content.model_dump_json().encode())
            file.seek(0)
            self.add(name, file)


def link_files(connection: Connection, storage: Storage, work: Workspace) -> tuple[list[str], int]:
    """A second name for each file takes no time and no space, and outlives a deletion."""
    names: list[str] = []
    missing = 0
    for name in names_in_use(connection):
        link = work.file(name)
        link.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.link(storage.file(name), link)
        except FileNotFoundError:
            missing += 1
        else:
            names.append(name)
    if missing and storage.uploads_are_off():
        raise Refused("The disk for uploads cannot be reached. Turn it on and try again.")
    return names, missing


def pack_table(
    packer: Packer, connection: Connection, name: str, columns: list[str], folder: Path
) -> PackedTable:
    command = sql.SQL("COPY {} ({}) TO STDOUT").format(
        sql.Identifier(name), sql.SQL(", ").join(map(sql.Identifier, columns))
    )
    # A tar file needs the size first, so this cannot go straight into it.
    with tempfile.TemporaryFile(dir=folder) as file:
        with (
            gzip.GzipFile(fileobj=file, mode="wb", compresslevel=6) as packed,
            driver(connection).cursor() as cursor,
        ):
            with cursor.copy(command) as copy:
                for block in copy:
                    packed.write(block)
            rows = cursor.rowcount
        file.seek(0)
        packer.add(f"database/{name}.gz", file)
    return PackedTable(name=name, columns=columns, rows=rows)


def create(engine: Engine, storage: Storage, output: BinaryIO) -> None:
    """Writes a backup of one moment, while the app goes on working."""
    with (
        only_one(engine),
        Workspace(storage, BACKUP) as work,
        engine.connect().execution_options(isolation_level="REPEATABLE READ") as connection,
    ):
        with Session(engine) as others, others.begin():
            tables = list_tables(others.connection())
            if not tables or not others.scalar(text("SELECT count(*) FROM users")):
                raise Refused("There is no library to back up yet.")
            # Files change only under this lock. It ends with this block, after a moment.
            wait_for_other_changes(others)
            # Nobody can change the form of a table until the backup is done.
            connection.execute(text(f"LOCK TABLE {', '.join(tables)} IN ACCESS SHARE MODE"))
            # From this question on, this connection sees the database as it is now.
            version = connection.execute(text("SELECT version_num FROM alembic_version"))
            about = About(
                format=FORMAT,
                layout=LAYOUT,
                made_at=datetime.now(UTC),
                database=version.scalar_one(),
                holds=holdings(connection, storage),
            )
            names, missing = link_files(connection, storage, work)

        with tarfile.open(fileobj=output, mode="w|", bufsize=BLOCK) as tar:
            packer = Packer(tar)
            packer.add_json("about.json", about, work.folder)
            packed = [
                pack_table(packer, connection, name, columns, work.folder)
                for name, columns in list_tables(connection).items()
            ]
            damaged = 0
            for name in names:
                with work.file(name).open("rb") as file:
                    digest = packer.add(name, file)
                # The folder of an upload is named after its content.
                damaged += name.startswith("uploads/") and digest != name.split("/")[1]
            sequences = connection.execute(
                text(
                    "SELECT sequencename, last_value FROM pg_sequences"
                    " WHERE schemaname = 'public' AND last_value IS NOT NULL"
                )
            )
            contents = Contents(
                files=dict(packer.files),
                tables=packed,
                sequences={name: value for name, value in sequences},
                missing=missing,
                damaged=damaged,
            )
            packer.add_json("contents.json", contents, work.folder)
        output.flush()


# Reading a backup


def known_versions() -> set[str]:
    scripts = ScriptDirectory.from_config(alembic_config())
    return {script.revision for script in scripts.walk_revisions()}


def read_about(data: bytes) -> About:
    try:
        found = json.loads(data)
        if found["format"] != FORMAT:
            raise Refused(FOREIGN)
        # Before looking at the rest, which may look different in a newer version.
        if found["layout"] > LAYOUT:
            raise Refused(NEWER)
        about = About.model_validate(found)
    except (ValueError, TypeError, KeyError) as error:
        raise Refused(FOREIGN) from error
    if about.database not in known_versions():
        raise Refused(NEWER)
    return about


def unpack(entry: IO[bytes], target: Path | None) -> str:
    """Reads a file to its end, and saves it if there is a target. Gives its hash."""
    reader = Reader(entry)
    if target is None:
        while reader.read(BLOCK):
            pass
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as file:
            shutil.copyfileobj(reader, file, BLOCK)
    return reader.hash.hexdigest()


def read_files(tar: tarfile.TarFile, work: Workspace | None) -> tuple[About, Contents]:
    about: About | None = None
    found: dict[str, tuple[int, str]] = {}
    for entry in tar:
        file = tar.extractfile(entry) if entry.isreg() else None
        if about is None:
            if file is None or entry.name != "about.json" or entry.size > MAX_JSON:
                raise Refused(FOREIGN)
            data = file.read()
            about = read_about(data)
            found[entry.name] = (len(data), hashlib.sha256(data).hexdigest())
        elif file is None or entry.name in found:
            raise Refused(DAMAGED)
        elif entry.name == "contents.json":
            if entry.size > MAX_JSON:
                raise Refused(DAMAGED)
            contents = Contents.model_validate_json(file.read())
            expected = {name: (one.size, one.sha256) for name, one in contents.files.items()}
            packed = {name for name in found if name.startswith("database/")}
            if found != expected or packed != {f"database/{t.name}.gz" for t in contents.tables}:
                raise Refused(DAMAGED)
            return about, contents
        elif not NAMES.fullmatch(entry.name):
            raise Refused(DAMAGED)  # also keeps names out that lead to another folder
        else:
            digest = unpack(file, work.file(entry.name) if work else None)
            found[entry.name] = (entry.size, digest)
    raise Refused(DAMAGED if about else FOREIGN)


def read(stream: BinaryIO, work: Workspace | None = None) -> tuple[About, Contents]:
    """Reads a whole backup and checks every byte. Unpacks it into `work`, if there is one."""
    try:
        tar = tarfile.open(fileobj=stream, mode="r|", bufsize=BLOCK)  # noqa: SIM115
    except (tarfile.TarError, ValueError, EOFError) as error:
        raise Refused(FOREIGN) from error
    with tar:
        try:
            return read_files(tar, work)
        except (tarfile.TarError, ValidationError, ValueError, EOFError) as error:
            raise Refused(DAMAGED) from error


# Restoring


def fill_database(
    connection: Connection, about: About, contents: Contents, work: Workspace
) -> None:
    """Replaces everything in the database, in the version of the backup, and then updates it."""
    # Postgres would write the rows it cannot store into its log, with the names in them.
    connection.execute(text("SET LOCAL log_min_messages = 'panic'"))
    connection.execute(text("SET LOCAL log_min_error_statement = 'panic'"))
    connection.execute(text("DROP SCHEMA public CASCADE"))
    connection.execute(text("CREATE SCHEMA public"))
    apply(connection, about.database)
    expected = {name: set(columns) for name, columns in list_tables(connection).items()}
    if expected != {table.name: set(table.columns) for table in contents.tables}:
        raise Refused(DAMAGED)
    for table in contents.tables:
        command = sql.SQL("COPY {} ({}) FROM STDIN").format(
            sql.Identifier(table.name), sql.SQL(", ").join(map(sql.Identifier, table.columns))
        )
        with driver(connection).cursor() as cursor:
            with (
                gzip.open(work.file(f"database/{table.name}.gz")) as packed,
                cursor.copy(command) as copy,
            ):
                while block := packed.read(BLOCK):
                    copy.write(block)
            if cursor.rowcount != table.rows:
                raise Refused(DAMAGED)
    for name, value in contents.sequences.items():
        connection.execute(
            text("SELECT setval(format('public.%I', CAST(:name AS text))::regclass, :value)"),
            {"name": name, "value": value},
        )
    apply(connection)
    connection.execute(text("ANALYZE"))


def place_files(storage: Storage, contents: Contents, work: Workspace, placed: list[Path]) -> None:
    """Puts the files next to those of the old library.

    A name contains the hash of the photo, so a file can only replace the same picture.
    """
    for name, details in contents.files.items():
        if not name.startswith(("uploads/", "previews/")):
            continue
        source, target = work.file(name), storage.file(name)
        # Exactly, because the app compares it to notice changed files.
        os.utime(source, ns=(details.modified_ns, details.modified_ns))
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            placed.append(target)
        source.replace(target)
    os.sync()


def note_old_uploads(connection: Connection, storage: Storage) -> None:
    """Together with the old library, its uploads have to go, even if a crash comes next."""
    needed = {file.parent for file in files_in_use(connection, storage)}
    old = [
        {"content_hash": bytes.fromhex(folder.name)}
        for folder in storage.uploads.glob("*")
        if folder not in needed and re.fullmatch("[0-9a-f]{64}", folder.name)
    ]
    if old:
        connection.execute(insert(UnfinishedDeletion), old)


def remove_unused(engine: Engine, storage: Storage, files: list[Path]) -> None:
    """Deletes those files that the database does not know."""
    with engine.connect() as connection:
        needed = files_in_use(connection, storage)
    for file in files:
        if file not in needed:
            file.unlink(missing_ok=True)
            with contextlib.suppress(OSError):  # not empty
                file.parent.rmdir()


def restore(
    engine: Engine, storage: Storage, stream: BinaryIO, replace: bool = False
) -> tuple[About, Contents]:
    """Replaces the library with a backup, or changes nothing. The app has to be stopped."""
    with only_one(engine), Workspace(storage, RESTORING) as work:
        with engine.connect() as connection:
            if not replace and not holdings(connection, storage).is_empty():
                raise Refused("There is a library already. It is only replaced when you say so.")
        about, contents = read(stream, work)
        placed: list[Path] = []
        try:
            # The old library stays until the end of this transaction, which changes everything
            # at once. Until then the new files lie unused next to the old ones.
            with engine.begin() as connection:
                fill_database(connection, about, contents, work)
                place_files(storage, contents, work, placed)
                note_old_uploads(connection, storage)
        except BaseException:
            # The database says which library it holds, even if the connection broke at the end.
            # If it does not answer, unused files stay. That is better than deleting too much.
            with contextlib.suppress(SQLAlchemyError, OSError):
                remove_unused(engine, storage, placed)
            raise
        try:
            old = [
                *storage.uploads.glob("*/*"),
                *storage.previews.glob("*/*"),
            ]
            remove_unused(engine, storage, old)
            for folder in {storage.new_previews, storage.incoming}:
                shutil.rmtree(folder, ignore_errors=True)
        except (SQLAlchemyError, OSError) as error:
            log.warning("Old photos are still in the storage: %s", type(error).__name__)
    return about, contents


def is_in_use(engine: Engine, patience: float = 5) -> bool:
    """Whether another program, such as the server, is connected to the database."""
    deadline = time.monotonic() + patience  # a program that has just stopped may still be listed
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        while connection.scalar(
            text(
                "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()"
                " AND backend_type = 'client backend' AND pid <> pg_backend_pid()"
            )
        ):
            if time.monotonic() > deadline:
                return True
            time.sleep(0.2)
    return False


# The command


def describe(about: About, contents: Contents) -> str:
    lines = [f"Backup of {about.made_at:%Y-%m-%d %H:%M} UTC. {about.holds}"]
    if contents.missing or contents.damaged:
        lines.append(
            "Warning: the library had already lost some of its own files."
            f" Missing: {contents.missing}, damaged: {contents.damaged}."
        )
    return "\n".join(lines)


def run(arguments: argparse.Namespace) -> None:
    if arguments.action == "check":
        print(describe(*read(sys.stdin.buffer)))
        return
    settings = Settings()  # pyright: ignore[reportCallIssue]  # filled from the environment
    storage = find_storage(settings)
    if storage is None:
        raise Refused("FACE_STORAGE_DIR is not set.")
    engine = database.connect(settings)
    if not database.is_reachable(engine):
        raise Refused("The database does not answer, or refuses the password in deploy/.env.")
    if arguments.action == "create":
        create(engine, storage, sys.stdout.buffer)
    elif arguments.action == "library":
        with engine.connect() as connection:
            held = holdings(connection, storage)
        if not held.is_empty():
            print(held)
    else:
        if is_in_use(engine):
            raise Refused("The app is still running. Stop it first.")
        print(describe(*restore(engine, storage, sys.stdin.buffer, arguments.replace)))


def explain(error: Exception) -> str:
    """Without the text of the error, which can contain names of people and files."""
    if isinstance(error, Refused):
        return str(error)
    if isinstance(error, OSError) and error.errno in {errno.ENOSPC, errno.EDQUOT}:
        return "There is not enough free space for Docker."
    return f"It failed: {type(error).__name__}"


def main() -> None:
    parser = argparse.ArgumentParser(prog="face-backup")
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("create", help="write a backup to the standard output")
    actions.add_parser("check", help="check the backup on the standard input")
    actions.add_parser("library", help="say what the library holds, or nothing if it is empty")
    restoring = actions.add_parser("restore", help="restore the backup on the standard input")
    restoring.add_argument("--replace", action="store_true", help="give up the library here")
    arguments = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(message)s")

    def stop(_number: int, _frame: FrameType | None) -> None:
        sys.exit("Stopped.")

    # As the first process of a container, it would otherwise ignore this.
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        run(arguments)
    except Exception as error:
        sys.exit(explain(error))
