"""What the owner has to know to keep Face going: the nightly backups (R7) and the space (R8).

Asks only the database. The server cannot reach the backups, and a NAS that is off would keep it
waiting.
"""

from datetime import datetime
from enum import StrEnum

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from face.nightly import TOO_OLD
from face.settings import Settings
from face.tables import (
    BackupProblem,
    NightlyBackup,
    PhotoFile,
    PreviewSpace,
    Role,
    Source,
    SourceKind,
    User,
)


class BackupWarning(StrEnum):
    FAILED = "failed"  # the last try, with a reason
    OLD = "old"  # nobody could say why, for example because the job never ran
    NEVER = "never"  # the same, and there is not a single one


class BackupState(BaseModel):
    nightly: bool  # false where nobody makes any, such as with Docker Compose
    warning: BackupWarning | None = None
    problem: BackupProblem | None = None
    good_at: datetime | None = None
    good_size: int | None = None  # unknown for one that was restored


class Space(BaseModel):
    """In bytes."""

    folder: int
    uploads: int
    previews: int | None  # until the scanner has counted them
    database: int


def backup_state(session: Session) -> BackupState:
    row = session.get(NightlyBackup, 1)
    too_old = func.now() - TOO_OLD
    warning = None
    if row and row.problem:
        warning = BackupWarning.FAILED
    elif row and row.good_at:
        if session.scalar(select(NightlyBackup.id).where(NightlyBackup.good_at < too_old)):
            warning = BackupWarning.OLD
    # A new library gets its first backup in the first night.
    elif session.scalar(select(User.id).where(User.role == Role.OWNER, User.created_at < too_old)):
        warning = BackupWarning.NEVER
    return BackupState(
        nightly=True,
        warning=warning,
        problem=row.problem if row else None,
        good_at=row.good_at if row else None,
        good_size=row.good_size if row else None,
    )


def space(session: Session) -> Space:
    sizes = {
        kind: int(size)
        for kind, size in session.execute(
            select(Source.kind, func.sum(PhotoFile.size))
            .join(PhotoFile, PhotoFile.source_id == Source.id)
            .where(PhotoFile.missing_since.is_(None))
            .group_by(Source.kind)
        )
    }
    return Space(
        folder=sizes.get(SourceKind.FOLDER, 0),
        uploads=sizes.get(SourceKind.UPLOADS, 0),
        previews=session.scalar(select(PreviewSpace.size)),
        database=session.execute(
            select(func.pg_database_size(func.current_database()))
        ).scalar_one(),
    )


def upkeep_routes(engine: Engine, settings: Settings) -> APIRouter:
    router = APIRouter(prefix="/api")

    @router.get("/backup")
    def backup() -> BackupState:  # pyright: ignore[reportUnusedFunction]
        if not settings.nightly_backups:
            return BackupState(nightly=False)
        with Session(engine) as session:
            return backup_state(session)

    @router.get("/space")
    def used_space() -> Space:  # pyright: ignore[reportUnusedFunction]
        with Session(engine) as session:
            return space(session)

    return router
