"""Backs up the library, checks backups and restores them. deploy/backup.sh is what people run.

A backup is one tar file, written to the standard output and read from the standard input:

    about.json           what this is, and the version of its database. First, to refuse it quickly.
    database/<table>.gz  the rows of one table, in the text format of Postgres' COPY
    uploads/, previews/  as in the storage folder, with the stills of movies
    contents.json        the size and SHA-256 of all of them. Last, so half a file never has it.

The nightly backups of `nightly.py` are the same, but with the database only.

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
import stat
import sys
import tarfile
import tempfile
import time
from collections.abc import Generator, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import FrameType
from typing import IO, Any, BinaryIO, cast

import psycopg
from alembic.script import ScriptDirectory
from psycopg import sql
from pydantic import BaseModel, ValidationError
from sqlalchemy import Connection, Engine, inspect, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from face import database, reach
from face.database import wait_for_other_changes
from face.library import Found
from face.photos import PHOTO_ENDINGS
from face.settings import Settings
from face.storage import OLD_FOLDER, Storage, find_storage, holds, remove_empty_folders
from face.tables import NightlyBackup, UnfinishedDeletion
from face.update_database import alembic_config, apply
from face.upload_names import key, numbered
from face.uploads import add_file, finish_deletions

log = logging.getLogger("face.backup")

FORMAT = "face-backup"
# Raise it when older versions of this file can no longer read a backup, unless they refuse it
# anyway because of the version of its database. That is why new names of uploads left it at 1.
LAYOUT = 1
BLOCK = 1024 * 1024
MAX_JSON = 200 * BLOCK
BACKUP_LOCK = 7_302  # any fixed number that differs from folder.CHECK_LOCK

# Everyone logs in again after a restore. Otherwise it would bring back logins that were ended.
# Leases end after a few minutes.
# Unfinished deletions are about the disk of one computer. Visitors stay out until the owner lets
# them in again, because the library may be somewhere else now, where more people can reach it.
# The last two are about the disks of one computer.
LEFT_OUT = {
    "alembic_version",
    "sessions",
    "helper_attempts",
    "helper_logins",
    "leases",
    "failed_logins",
    "unfinished_deletions",
    "visitor_access",
    "nightly_backup",
    "preview_space",
}

NAMES = re.compile(
    r"database/[a-z0-9_]+\.gz"
    r"|uploads/([0-9a-f]{64}|[0-9]{4}/[0-9]{2})/(?!\.{1,2}$)[^/\x00]+"
    r"|previews/[0-9a-f]{2}/[0-9a-f]{64}(/[0-9]{1,18})?\.jpg"
)

FILES = ("uploads/", "previews/")

FOREIGN = "This file is not a backup of Face."
DAMAGED = "This backup is damaged or incomplete."
UPLOADS_OFF = "The disk for uploads cannot be reached. Turn it on and try again."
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
    # A nightly backup has no uploads and previews in it. Versions of Face that do not know this
    # refuse such a file anyway, because its database is newer.
    only_database: bool = False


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


def uploads_on_disk(storage: Storage) -> Iterator[Path]:
    """The photos there, relative to the uploads. Also those that the database does not know."""
    for file in storage.uploads.rglob("*"):
        path = file.relative_to(storage.uploads)
        # Not the folders that a NAS keeps for itself.
        hidden = any(part[0] in ".@#" for part in path.parts)
        if file.suffix.lower() in PHOTO_ENDINGS and not hidden:
            yield path


def holdings(connection: Connection, storage: Storage | None) -> Holdings:
    """Without a storage, only what the database knows."""
    held = Holdings()
    # Counted on the disk, because uploads can outlive a lost database.
    held.uploads = (
        sum(1 for _ in uploads_on_disk(storage)) if storage else len(known_uploads(connection))
    )
    if inspect(connection).has_table("answers"):
        for name, question in {
            "accounts": "SELECT count(*) FROM users",
            "photos": "SELECT count(*) FROM photos",
            "people": "SELECT count(*) FROM people WHERE name IS NOT NULL",
            "answers": "SELECT count(*) FROM answers",
        }.items():
            setattr(held, name, connection.scalar(text(question)))
    return held


@dataclass(frozen=True)
class KnownUpload:
    path: str
    content_hash: bytes
    size: int | None
    modified_ns: int | None


def known_uploads(connection: Connection) -> list[KnownUpload]:
    """In plain SQL, to work with older versions. There, the folder says what the content is."""
    inspector = inspect(connection)
    if not inspector.has_table("photo_files"):
        return []
    if inspector.has_table("uploads"):
        content_hash, join = "u.content_hash", "JOIN uploads u ON u.photo_file_id = f.id"
    else:
        content_hash, join = "decode(substring(f.path from '^[0-9a-f]{64}'), 'hex')", ""
    question = f"""
        SELECT f.path, coalesce({content_hash}, '') AS content_hash, f.size, f.modified_ns
        FROM photo_files f JOIN sources s ON s.id = f.source_id {join}
        WHERE s.kind = 'uploads' ORDER BY f.id
    """  # noqa: S608  # nothing in it comes from outside
    return [KnownUpload(**row) for row in connection.execute(text(question)).mappings()]


def leftover_uploads(connection: Connection) -> list[KnownUpload]:
    """What still had to be deleted. Older versions knew only folders: see `old_folders`."""
    inspector = inspect(connection)
    if not inspector.has_table("uploads"):
        return []
    rows = connection.execute(
        text("SELECT path, content_hash, size, modified_ns FROM unfinished_deletions")
    )
    return [KnownUpload(**row) for row in rows.mappings()]


def names_in_use(connection: Connection) -> list[str]:
    """The uploads, previews and stills the database knows, as they are called in a backup."""
    inspector = inspect(connection)
    if not inspector.has_table("photo_files"):
        return []
    previews = connection.scalars(text("SELECT content_hash FROM photos ORDER BY id"))
    stills: Iterable[Any] = ()
    if any(column["name"] == "seen_at_ms" for column in inspector.get_columns("faces")):
        stills = connection.execute(
            text(
                "SELECT DISTINCT encode(content_hash, 'hex') AS digest, seen_at_ms FROM faces"
                " JOIN photos ON photos.id = photo_id WHERE seen_at_ms IS NOT NULL ORDER BY 1, 2"
            )
        )
    return [
        *(f"uploads/{upload.path}" for upload in known_uploads(connection)),
        *(f"previews/{digest[:2]}/{digest}.jpg" for digest in map(bytes.hex, previews)),
        *(f"previews/{one.digest[:2]}/{one.digest}/{one.seen_at_ms}.jpg" for one in stills),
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

    def remove(self, disks: Iterable[Path] | None = None) -> None:
        for folder in self.folders if disks is None else {disk / self.name for disk in disks}:
            shutil.rmtree(folder, ignore_errors=True)

    def __enter__(self) -> Workspace:
        self.remove()
        for folder in self.folders:
            folder.mkdir(mode=0o700, parents=True)
        return self

    def __exit__(self, *_: object) -> None:
        self.remove()


BACKUP, RESTORING = "backup", "restoring"


def forget_interrupted(
    engine: Engine, storage: Storage, disks: Iterable[Path] | None = None
) -> None:
    """Deletes what a killed backup or restore left, so that no deleted photo lives on there.

    On all disks of the storage, or only on these.
    """
    with contextlib.suppress(Refused), only_one(engine):
        for name in (BACKUP, RESTORING):
            Workspace(storage, name).remove(disks)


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


def link_files(connection: Connection, work: Workspace) -> tuple[list[str], int]:
    """A second name for each file takes no time and no space, and outlives a deletion."""
    storage = work.storage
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
        raise Refused(UPLOADS_OFF)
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
    with only_one(engine), Workspace(storage, BACKUP) as work:
        pack(engine, output, work.folder, work)


def pack(engine: Engine, output: BinaryIO, folder: Path, work: Workspace | None) -> About:
    """`folder` is for temporary files. Without `work`, only the database is packed."""
    with engine.connect().execution_options(isolation_level="REPEATABLE READ") as connection:
        with Session(engine) as others, others.begin():
            tables = list_tables(others.connection())
            if not tables or not others.scalar(text("SELECT count(*) FROM users")):
                raise Refused("There is no library to back up yet.")
            # While this lock is there, no file that the database knows can go: that happens only
            # after the end of another transaction. The lock ends with this block, after a moment.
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
                holds=holdings(connection, work.storage if work else None),
                only_database=work is None,
            )
            names, missing = link_files(connection, work) if work else ([], 0)
            linked = [(name, work.file(name)) for name in names] if work else []
            hashes = {
                f"uploads/{upload.path}": upload.content_hash.hex()
                for upload in known_uploads(connection)
            }

        with tarfile.open(fileobj=output, mode="w|", bufsize=BLOCK) as tar:
            packer = Packer(tar)
            packer.add_json("about.json", about, folder)
            packed = [
                pack_table(packer, connection, name, columns, folder)
                for name, columns in list_tables(connection).items()
            ]
            damaged = 0
            for name, link in linked:
                with link.open("rb") as file:
                    digest = packer.add(name, file)
                damaged += digest != hashes.get(name, digest)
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
            packer.add_json("contents.json", contents, folder)
        output.flush()
    return about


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
            if about.only_database and any(name.startswith(FILES) for name in found):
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


def place_files(
    connection: Connection,
    storage: Storage,
    contents: Contents,
    work: Workspace,
    placed: list[Path],
) -> None:
    """Puts the files next to those of the old library, which stay as they are.

    The name of a preview contains the hash of the photo, so it can only replace the same picture.
    """
    in_use = {key(name) for name in contents.files}
    for name, details in contents.files.items():
        if not name.startswith(FILES):
            continue
        source, target = work.file(name), storage.file(name)
        # Exactly, because the app compares it to notice changed files.
        os.utime(source, ns=(details.modified_ns, details.modified_ns))
        if name.startswith("uploads/"):
            place_upload(connection, storage, source, name, details, in_use, placed)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            placed.append(target)
        source.replace(target)
    os.sync()


def place_upload(
    connection: Connection,
    storage: Storage,
    source: Path,
    name: str,
    details: PackedFile,
    in_use: set[str],
    placed: list[Path],
) -> None:
    """Under its own name, or under the next free one if another photo has that.

    Nobody could give both libraries what they need under one name. The new name is part of the
    transaction that brings the new library, like everything else.
    """
    for candidate in numbered(name):
        if candidate != name and key(candidate) in in_use:
            continue
        target = storage.file(candidate)
        if is_same(target, details):
            source.replace(target)  # which also gives it the right time
        else:
            if os.path.lexists(target):
                continue
            placed.append(target)  # before it is there, in case something stops this right after
            try:
                storage.place(source, candidate.removeprefix("uploads/"))
            except FileExistsError:
                placed.remove(target)
                continue
        if candidate != name:
            in_use.add(key(candidate))
            connection.execute(
                text(
                    "UPDATE photo_files SET path = :new WHERE path = :old"
                    " AND source_id IN (SELECT id FROM sources WHERE kind = 'uploads')"
                ),
                {"old": name.removeprefix("uploads/"), "new": candidate.removeprefix("uploads/")},
            )
        return


def is_same(file: Path, details: PackedFile) -> bool:
    try:
        found = file.lstat()
        if not stat.S_ISREG(found.st_mode) or found.st_size != details.size:
            return False
        return holds(file, bytes.fromhex(details.sha256))
    except FileNotFoundError, NotADirectoryError:
        return False


def old_folders(storage: Storage) -> list[KnownUpload]:
    """Folders from before version 0012, also those that no database knows."""
    return [
        KnownUpload(folder.name, bytes.fromhex(folder.name), None, None)
        for folder in storage.uploads.glob("*")
        if OLD_FOLDER.fullmatch(folder.name)
    ]


def note_old_uploads(connection: Connection, old: list[KnownUpload]) -> None:
    """Together with the old library, its uploads have to go, even if a crash comes next.

    Only those. Other files can belong to somebody who has put them there.
    """
    needed = {key(upload.path) for upload in known_uploads(connection)}
    needed |= {path.split("/")[0] for path in needed}  # the folders of version 1
    unneeded = [
        asdict(upload) for upload in old if upload.content_hash and key(upload.path) not in needed
    ]
    if unneeded:
        connection.execute(insert(UnfinishedDeletion).on_conflict_do_nothing(), unneeded)


def remove_unused(engine: Engine, storage: Storage, files: list[Path]) -> None:
    """Deletes those files that the database does not know."""
    with engine.connect() as connection:
        needed = files_in_use(connection, storage)
    for file in files:
        if file not in needed:
            file.unlink(missing_ok=True)
            top = storage.uploads if file.is_relative_to(storage.uploads) else storage.previews
            remove_empty_folders(file, top)


def restore(
    engine: Engine, storage: Storage, stream: BinaryIO, replace: bool = False
) -> tuple[About, Contents]:
    """Replaces the library with a backup, or changes nothing. The app has to be stopped.

    A backup of only the database leaves all uploads where they are, and the library gets those
    that it does not know. The scanner makes the previews that are missing.
    """

    disk = storage.uploads_disk
    if storage.apart and not (reach.answers(disk) and os.access(disk, os.W_OK)):
        raise Refused(UPLOADS_OFF)

    def expect_nothing(where: Storage | None) -> None:
        with engine.connect() as connection:
            if not replace and not holdings(connection, where).is_empty():
                raise Refused("There is a library already. It is only replaced when you say so.")

    with only_one(engine), Workspace(storage, RESTORING) as work:
        expect_nothing(None)
        about, contents = read(stream, work)
        if not about.only_database:
            expect_nothing(storage)
        placed: list[Path] = []
        try:
            # The old library stays until the end of this transaction, which changes everything
            # at once. Until then the new files lie unused next to the old ones.
            with engine.begin() as connection:
                old = leftover_uploads(connection)
                names = original_names(connection)
                if not about.only_database:
                    old += known_uploads(connection) + old_folders(storage)
                fill_database(connection, about, contents, work)
                place_files(connection, storage, contents, work, placed)
                note_old_uploads(connection, old)
                if about.only_database:
                    note_restored(connection, about)
        except BaseException:
            # The database says which library it holds, even if the connection broke at the end.
            # If it does not answer, unused files stay. That is better than deleting too much.
            with contextlib.suppress(SQLAlchemyError, OSError):
                remove_unused(engine, storage, placed)
            raise
        try:
            previews = [file for file in storage.previews.rglob("*") if file.is_file()]
            remove_unused(engine, storage, previews)
            finish_deletions(engine, storage)
            for folder in {storage.new_previews, storage.incoming}:
                shutil.rmtree(folder, ignore_errors=True)
        except (SQLAlchemyError, OSError) as error:
            log.warning("Old photos are still in the storage: %s", type(error).__name__)
        if about.only_database:
            add_unknown_uploads(engine, storage, names)
    return about, contents


def original_names(connection: Connection) -> dict[str, str]:
    """What the uploads were called when they came, for `add_unknown_uploads`."""
    if not inspect(connection).has_table("uploads"):
        return {}
    question = "SELECT f.path, u.name FROM uploads u JOIN photo_files f ON f.id = u.photo_file_id"
    return {row.path: row.name for row in connection.execute(text(question))}


def note_restored(connection: Connection, about: About) -> None:
    """The restored file is the last good backup of this library, until the next night."""
    note = {"tried_at": about.made_at, "good_at": about.made_at}
    connection.execute(insert(NightlyBackup).values(id=1, **note))


def add_unknown_uploads(engine: Engine, storage: Storage, names: dict[str, str]) -> None:
    """Uploads from after the backup belong to the library too. They are scanned as if new."""
    added = failed = 0
    try:
        with engine.connect() as connection:
            known = {key(upload.path): upload for upload in known_uploads(connection)}
            leaving = {key(upload.path) for upload in leftover_uploads(connection)}
        for path in map(str, uploads_on_disk(storage)):
            if key(path) in leaving or not NAMES.fullmatch(f"uploads/{path}"):
                continue
            try:
                added += add_unknown(engine, storage, path, known.get(key(path)), names.get(path))
            except OSError:
                failed += 1
    except (SQLAlchemyError, OSError) as error:
        log.warning("Not all uploads were looked at: %s", type(error).__name__)
    if added:
        log.warning("Uploads that came after the backup, and are in the library again: %d", added)
    if failed:
        log.warning("Uploads that cannot be read, and are not in the library: %d", failed)


def add_unknown(
    engine: Engine, storage: Storage, path: str, known: KnownUpload | None, name: str | None
) -> bool:
    file = storage.upload(path)
    details = file.lstat()
    if not stat.S_ISREG(details.st_mode) or not details.st_size:
        return False
    if known and (details.st_size, details.st_mtime_ns) == (known.size, known.modified_ns):
        return False
    with file.open("rb") as opened:
        digest = hashlib.file_digest(opened, "sha256").digest()
    if known:
        if digest == known.content_hash:
            return False
        # The upload with this name was deleted after the backup, and another one got the name.
        path = another_place(engine, storage, path)
    with Session(engine) as session, session.begin():
        found = Found(details.st_size, details.st_mtime_ns, supported=True)
        return add_file(session, path, name or file.name, digest, found) is not None


def another_place(engine: Engine, storage: Storage, path: str) -> str:
    with engine.connect() as connection:
        used = {key(upload.path) for upload in known_uploads(connection)}
        used |= {key(upload.path) for upload in leftover_uploads(connection)}
    for candidate in numbered(path):
        if key(candidate) not in used:
            try:
                storage.place(storage.upload(path), candidate)
            except FileExistsError:
                continue
            storage.upload(path).unlink(missing_ok=True)
            return candidate
    raise AssertionError  # there is always a next number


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
    if about.only_database:
        lines.append("It holds only the database, without uploads and previews.")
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
    if arguments.action == "library" and arguments.only_database:
        with database.connect(settings).connect() as connection:
            held = holdings(connection, None)
        if not held.is_empty():
            print(held)
        return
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
    library = actions.add_parser(
        "library", help="say what the library holds, or nothing if it is empty"
    )
    library.add_argument(
        "--only-database", action="store_true", help="do not count uploads that it does not know"
    )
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
