"""The addresses for a computer that helps with scanning, and for the owner who allows it (S6).

The command on that computer asks for a login and shows a short code. The owner logs in to the
website through iam, types the code there, and allows it. Only then does the command get a token,
once. It knows neither a password nor anything about iam.
"""

import asyncio
import hashlib
import secrets
from collections.abc import AsyncIterator, Callable
from datetime import datetime, timedelta
from typing import Annotated

import anyio
from anyio.to_thread import run_sync
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import Engine, delete, func, select, text, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from face.folders import find_folders
from face.helpers import LEASE, MOST_BYTES, Gone, Helpers, Lent, Refused, close
from face.ids import Id
from face.login import CurrentLogin, count_attempt, forget_failures, hash_token, helper_token
from face.photo_routes import progress
from face.settings import Settings
from face.storage import Storage
from face.tables import HelperAttempt, HelperLogin
from face.version import this_version

ATTEMPT_LENGTH = timedelta(minutes=10)
MOST_ATTEMPTS = 50  # waiting at the same time. A new one takes the place of the oldest.
LOGIN_LENGTH = timedelta(hours=24)
LEAST_PAUSE = timedelta(seconds=1)  # between two questions of the same command
# Without vowels, so that no words appear, and without letters that look alike.
LETTERS = "BCDFGHJKLMNPQRSTVWXZ"
CODE_LENGTH = 8  # 25 billion codes

PART = 1024**2  # bytes to read and send at once
AT_ONCE = 4  # results. Each can take 25 MB, and a connection to the database.
LONGEST_WAIT = 120  # seconds for a result to arrive


class Start(BaseModel):
    secret: str  # for asking whether the owner has allowed it
    code: str  # to be shown and typed
    seconds: int  # until both end


class Secret(BaseModel):
    secret: Annotated[str, Field(max_length=100)]


class Token(BaseModel):
    token: str | None  # empty while the owner has not decided yet


class Code(BaseModel):
    code: Annotated[str, Field(max_length=100)]


class Helper(BaseModel):
    id: int
    started_at: datetime
    expires_at: datetime


class HelperList(BaseModel):
    helpers: list[Helper]  # the newest first
    may_allow: bool  # logged in through iam, and not with the password


class Left(BaseModel):
    """How the scan is going, as the web interface counts it."""

    total: int
    done: int
    skipped: int
    waiting: int
    checking: bool  # more photos may follow
    folder_off: bool


Keys = Annotated[list[Annotated[str, Field(max_length=100)]], Field(max_length=1000)]


class Held(BaseModel):
    photos: Keys


def hash_code(code: str) -> bytes:
    """People may type it in small letters, and with or without the dash."""
    return hash_token("".join(letter for letter in code.upper() if letter in LETTERS))


def same_version(face_version: Annotated[str, Header()] = "") -> None:
    if face_version != this_version():
        raise HTTPException(409, "another version")


async def read_result(request: Request) -> bytes:
    if int(request.headers.get("content-length") or 0) > MOST_BYTES:
        raise HTTPException(413, "too large")
    said = bytearray()
    async for part in request.stream():
        said += part
        if len(said) > MOST_BYTES:
            raise HTTPException(413, "too large")
    return bytes(said)


def helper_routes(engine: Engine, settings: Settings, storage: Storage | None) -> APIRouter:
    router = APIRouter(prefix="/api")
    folders = find_folders(settings)
    helpers = Helpers(engine, storage, folders) if storage else None
    # Threads of their own. If a NAS stops answering, or many results arrive at once, there are
    # still threads for the website.
    for_files = anyio.CapacityLimiter(8)
    for_results = anyio.CapacityLimiter(AT_ONCE)
    few_results = asyncio.Semaphore(AT_ONCE)

    def lending() -> Helpers:
        if helpers is None:
            raise HTTPException(503, "no storage")
        return helpers

    def how_far() -> Left:
        with Session(engine) as session:
            now = progress(session, folders)
        return Left(
            **now.model_dump(include=set(Left.model_fields)),
            folder_off=lending().is_waiting_for_folder(),
        )

    # Logging in

    @router.post("/helper/login", dependencies=[Depends(same_version)])
    def ask() -> Start:  # pyright: ignore[reportUnusedFunction]
        secret = secrets.token_urlsafe(32)
        code = "".join(secrets.choice(LETTERS) for _ in range(CODE_LENGTH))
        with Session(engine) as session, session.begin():
            session.execute(text("LOCK TABLE helper_attempts IN SHARE ROW EXCLUSIVE MODE"))
            others = select(HelperAttempt.secret_hash).order_by(HelperAttempt.expires_at.desc())
            session.execute(
                delete(HelperAttempt).where(
                    (HelperAttempt.expires_at <= func.now())
                    | HelperAttempt.secret_hash.in_(others.offset(MOST_ATTEMPTS - 1))
                )
            )
            session.add(
                HelperAttempt(
                    secret_hash=hash_token(secret),
                    code_hash=hash_code(code),
                    expires_at=func.now() + ATTEMPT_LENGTH,
                    asked_at=func.now() - LEAST_PAUSE,
                )
            )
        half = CODE_LENGTH // 2
        return Start(
            secret=secret,
            code=f"{code[:half]}-{code[half:]}",
            seconds=int(ATTEMPT_LENGTH.total_seconds()),
        )

    @router.post("/helper/login/token")
    def get_token(asked: Secret) -> Token:  # pyright: ignore[reportUnusedFunction]
        """Gives the token once. After that, the attempt is used up."""
        this = HelperAttempt.secret_hash == hash_token(asked.secret)
        with Session(engine) as session, session.begin():
            user_id = session.scalar(
                delete(HelperAttempt)
                .where(this, HelperAttempt.expires_at > func.now())
                .where(HelperAttempt.user_id.is_not(None))
                .returning(HelperAttempt.user_id)
            )
            if user_id is not None:
                token = secrets.token_urlsafe(32)
                # The command goes on with its photos after a new login, so their leases stay
                # until they have ended as well.
                over = HelperLogin.expires_at <= func.now() - LEASE
                session.execute(delete(HelperLogin).where(over))
                session.add(
                    HelperLogin(
                        token_hash=hash_token(token),
                        user_id=user_id,
                        expires_at=func.now() + LOGIN_LENGTH,
                    )
                )
                return Token(token=token)
            asked_at = session.scalar(
                select(HelperAttempt.asked_at).where(this, HelperAttempt.expires_at > func.now())
            )
            if asked_at is None:
                raise HTTPException(410, "too late")
            in_time = session.scalar(
                update(HelperAttempt)
                .where(this, HelperAttempt.asked_at <= func.now() - LEAST_PAUSE)
                .values(asked_at=func.now())
                .returning(HelperAttempt.secret_hash)
            )
            if in_time is None:
                raise HTTPException(429, "too many attempts", headers={"Retry-After": "1"})
        return Token(token=None)

    @router.get("/helpers")
    def list_helpers(login: CurrentLogin) -> HelperList:  # pyright: ignore[reportUnusedFunction]
        with Session(engine) as session:
            found = session.scalars(
                select(HelperLogin)
                .where(HelperLogin.expires_at > func.now())
                .order_by(HelperLogin.id.desc())
            )
            return HelperList(
                helpers=[
                    Helper(id=one.id, started_at=one.started_at, expires_at=one.expires_at)
                    for one in found
                ],
                may_allow=login.through_iam,
            )

    @router.post("/helpers", status_code=204)
    def allow(typed: Code, login: CurrentLogin) -> None:  # pyright: ignore[reportUnusedFunction]
        if not login.through_iam:
            raise HTTPException(403, "only through iam")
        # Counted like wrong passwords, under a name that no account can have.
        guesses = f"\x1fhelper {login.user_id}"
        count_attempt(engine, guesses)
        with Session(engine) as session, session.begin():
            allowed = session.scalar(
                update(HelperAttempt)
                .where(
                    HelperAttempt.code_hash == hash_code(typed.code),
                    HelperAttempt.expires_at > func.now(),
                    HelperAttempt.user_id.is_(None),
                )
                .values(user_id=login.user_id)
                .returning(HelperAttempt.user_id)
            )
            if allowed is None:
                raise HTTPException(404, "no such code")
            forget_failures(session, guesses)

    @router.delete("/helpers/{helper_id}", status_code=204)
    def end(helper_id: Id) -> None:  # pyright: ignore[reportUnusedFunction]
        with Session(engine) as session, session.begin():
            session.execute(delete(HelperLogin).where(HelperLogin.id == helper_id))

    # Working

    async def in_files[T](work: Callable[[], T]) -> T:
        return await run_sync(work, limiter=for_files)

    async def send(lent: Lent) -> AsyncIterator[bytes]:
        """The whole file, without holding it in memory. The hash is stored before the last part
        leaves, because the result can arrive a moment later."""
        found = lending()
        digest = hashlib.sha256()
        left = lent.details.st_size

        def read() -> bytes:
            nonlocal left
            part = lent.file.read(min(PART, left))
            if left and not part:
                raise BlockingIOError  # it has become shorter
            digest.update(part)
            left -= len(part)
            if not left:
                found.sent(lent, digest.digest())
            return part

        try:
            while True:
                try:
                    part = await in_files(read)
                except OSError as error:
                    await in_files(lambda error=error: found.cannot_read(lent.key, lent.job, error))
                    return  # too short, so the helper throws it away
                yield part
                if not left:
                    return
        finally:
            with anyio.CancelScope(shield=True):
                if left:
                    await in_files(lambda: found.give_back([lent.key]))
                await in_files(lambda: close(lent))

    @router.post("/helper/photos", dependencies=[Depends(same_version)])
    async def next_photo(request: Request) -> Response:  # pyright: ignore[reportUnusedFunction]
        """A waiting photo as it is. JSON instead when there is none for now."""
        token_hash = hash_token(helper_token(request))
        try:
            lent = await in_files(lambda: lending().lend(token_hash))
        except Gone:
            raise HTTPException(401, "not logged in") from None
        if lent is None:
            return JSONResponse((await in_files(how_far)).model_dump())
        return StreamingResponse(
            send(lent),
            media_type="application/octet-stream",
            headers={
                "Content-Length": str(lent.details.st_size),
                "Face-Photo": lent.key,
                "Cache-Control": "no-store",
            },
        )

    @router.put("/helper/photos/{key}", status_code=204, dependencies=[Depends(same_version)])
    async def take_result(key: str, request: Request) -> None:  # pyright: ignore[reportUnusedFunction]
        async with few_results:
            try:
                async with asyncio.timeout(LONGEST_WAIT):
                    said = await read_result(request)
            except TimeoutError:
                raise HTTPException(408, "too slow") from None
            try:
                await run_sync(lending().receive, key, said, limiter=for_results)
            except Refused:
                raise HTTPException(422, "not a result") from None
            except Gone:
                raise HTTPException(410, "too late") from None
            except SQLAlchemyError as error:
                raise HTTPException(503, "try again") from error

    @router.post("/helper/alive", dependencies=[Depends(same_version)])
    def stay(held: Held) -> Left:  # pyright: ignore[reportUnusedFunction]
        lending().keep(held.photos)
        return how_far()

    @router.post("/helper/stop", status_code=204)
    def leave(held: Held, request: Request) -> None:  # pyright: ignore[reportUnusedFunction]
        """Ends the login, and with it the leases of all its photos."""
        lending().give_back(held.photos)  # those from before the last login, too
        token = helper_token(request)
        with Session(engine) as session, session.begin():
            session.execute(delete(HelperLogin).where(HelperLogin.token_hash == hash_token(token)))

    return router
