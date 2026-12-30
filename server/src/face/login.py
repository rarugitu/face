"""Logging in, and the guard that keeps everyone else out.

The guard runs before every route, and rights.py says who may use which. A new route is therefore
only for the owner, until it is added there. gate.py sends away many requests before that, without
reading them.
"""

import hashlib
import secrets
import threading
from dataclasses import dataclass
from datetime import timedelta
from typing import Annotated, Self

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, SecretStr, StringConstraints
from sqlalchemy import Engine, delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from face.rights import Who, who_may
from face.tables import FailedLogin, LoginSession, Role, User

COOKIE = "face_session"
SESSION_LENGTH = timedelta(days=30)

FREE_ATTEMPTS = 5  # typing mistakes happen
FIRST_WAIT = 5  # seconds, doubled after each further failure
LONGEST_WAIT = 15 * 60
FORGET_FAILURES_AFTER = timedelta(days=1)

Name = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[^\x00-\x1f\x7f]+$"
    ),
]
Password = Annotated[SecretStr, Field(max_length=200)]
NewPassword = Annotated[SecretStr, Field(min_length=10, max_length=200)]


class Credentials(BaseModel):
    name: Name
    password: Password


class NewOwner(BaseModel):
    name: Name
    password: NewPassword


class PasswordChange(BaseModel):
    current: Password | None = None  # not needed for replacing a first password
    new: NewPassword


class Account(BaseModel):
    name: str
    role: Role
    must_choose_password: bool  # until then, this account can do nothing else

    @classmethod
    def of(cls, user: User) -> Self:
        return cls(name=user.name, role=user.role, must_choose_password=user.must_choose_password)


class SessionState(BaseModel):
    needs_setup: bool  # there is no owner yet
    account: Account | None


@dataclass(frozen=True)
class Login:
    """Who is making a request."""

    user_id: int
    account: Account
    token_hash: bytes

    @property
    def is_owner(self) -> bool:
        return self.account.role == Role.OWNER


class Passwords:
    """Works on one password at a time, because each takes 64 MB of memory."""

    def __init__(self) -> None:
        self._hasher = PasswordHasher()
        self._lock = threading.Lock()
        self._nobody = self.hash(secrets.token_urlsafe())

    def hash(self, password: str) -> str:
        with self._lock:
            return self._hasher.hash(password)

    def matches(self, password: str, password_hash: str | None) -> bool:
        """Takes as long for a name that does not exist, so that nobody can find out names."""
        with self._lock:
            try:
                self._hasher.verify(password_hash or self._nobody, password)
            except VerifyMismatchError:
                return False
        return password_hash is not None


def hash_token(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def find_login(engine: Engine, request: Request) -> Login | None:
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    token_hash = hash_token(token)
    with Session(engine) as session:
        user = session.scalar(
            select(User)
            .join(LoginSession)
            .where(LoginSession.token_hash == token_hash, LoginSession.expires_at > func.now())
        )
        if user is None:
            return None
        return Login(user.id, Account.of(user), token_hash)


def current_login(request: Request) -> Login:
    """For routes that need to know who is asking. The guard has already checked the login."""
    return request.state.login


CurrentLogin = Annotated[Login, Depends(current_login)]


def make_guard(engine: Engine):
    def guard(request: Request) -> None:
        who = who_may(request.method, getattr(request.scope.get("route"), "path", None))
        if who is Who.ANYONE:
            return
        login = find_login(engine, request)
        if login is None:
            raise HTTPException(401, "not logged in")
        if login.account.must_choose_password and who is not Who.NEW:
            raise HTTPException(403, "choose a password first")
        if who is Who.OWNER and not login.is_owner:
            raise HTTPException(403, "only for the owner")
        request.state.login = login

    return guard


def refuse_removed_accounts(app: FastAPI) -> None:
    """Someone can still be doing something in the moment in which their account is removed.

    The database then refuses to store it, because it would belong to nobody.
    """

    def explain(_request: Request, error: Exception) -> JSONResponse:
        cause = getattr(error, "orig", None)
        name = getattr(getattr(cause, "diag", None), "constraint_name", None) or ""
        if not (name.startswith("fk_") and name.endswith("_user_id")):
            raise error
        return JSONResponse({"detail": "not logged in"}, 401)

    app.add_exception_handler(IntegrityError, explain)


def count_attempt(engine: Engine, name: str) -> None:
    """Counts a login as failed until forget_failures is called, or refuses it for now.

    Counting comes before checking the password, so that many attempts at the same moment cannot
    slip through. Names are stored as hashes, because people type passwords in the wrong field.
    """
    key = name_key(name)
    wait = func.make_interval(
        0, 0, 0, 0, 0, 0,
        func.least(
            LONGEST_WAIT,
            FIRST_WAIT * func.power(2, func.least(FailedLogin.failures, 30) - FREE_ATTEMPTS),
        ),
    )  # fmt: skip
    may_try_at = FailedLogin.last_at + wait
    with Session(engine) as session, session.begin():
        session.execute(
            delete(FailedLogin).where(FailedLogin.last_at < func.now() - FORGET_FAILURES_AFTER)
        )
        counted = session.scalar(
            insert(FailedLogin)
            .values(name_hash=key, failures=1)
            .on_conflict_do_update(
                index_elements=[FailedLogin.name_hash],
                set_={"failures": FailedLogin.failures + 1, "last_at": func.now()},
                where=(FailedLogin.failures < FREE_ATTEMPTS) | (may_try_at <= func.now()),
            )
            .returning(FailedLogin.failures)
        )
        if counted is None:
            seconds = session.scalar(
                select(func.ceil(func.extract("epoch", may_try_at - func.now()))).where(
                    FailedLogin.name_hash == key
                )
            )
            raise HTTPException(
                429, "too many attempts", headers={"Retry-After": str(max(1, int(seconds or 1)))}
            )


def forget_failures(session: Session, name: str) -> None:
    session.execute(delete(FailedLogin).where(FailedLogin.name_hash == name_key(name)))


def name_key(name: str):
    """Made by the database, so that it treats capitals the same way as the search for a user."""
    return func.sha256(func.convert_to(func.lower(name), "UTF8"))


def start_session(session: Session, user_id: int, request: Request, response: Response) -> None:
    token = secrets.token_urlsafe(32)
    session.execute(delete(LoginSession).where(LoginSession.expires_at <= func.now()))
    session.add(
        LoginSession(
            token_hash=hash_token(token),
            user_id=user_id,
            expires_at=func.now() + SESSION_LENGTH,
        )
    )
    response.set_cookie(
        COOKIE,
        token,
        max_age=int(SESSION_LENGTH.total_seconds()),
        httponly=True,
        samesite="lax",
        # On the Mac the app has no HTTPS, and Safari would then refuse a secure cookie.
        secure=request.url.scheme == "https",
    )


def has_users(session: Session) -> bool:
    return session.scalar(select(User.id).limit(1)) is not None


def login_routes(engine: Engine, passwords: Passwords) -> APIRouter:
    router = APIRouter(prefix="/api")

    @router.get("/session")
    def session_state(request: Request) -> SessionState:  # pyright: ignore[reportUnusedFunction]
        login = find_login(engine, request)
        with Session(engine) as session:
            return SessionState(
                needs_setup=not has_users(session), account=login.account if login else None
            )

    @router.post("/setup")
    def setup(owner: NewOwner, request: Request, response: Response) -> Account:  # pyright: ignore[reportUnusedFunction]
        """Creates the first account. Works only once, so there is no way to sign up."""
        with Session(engine) as session, session.begin():
            # Two visitors at the same moment must not both become the owner.
            session.execute(text("LOCK TABLE users IN SHARE ROW EXCLUSIVE MODE"))
            if has_users(session):
                raise HTTPException(409, "already set up")
            user = User(
                name=owner.name,
                password_hash=passwords.hash(owner.password.get_secret_value()),
                role=Role.OWNER,
            )
            session.add(user)
            session.flush()
            start_session(session, user.id, request, response)
            return Account.of(user)

    @router.post("/login")
    def log_in(credentials: Credentials, request: Request, response: Response) -> Account:  # pyright: ignore[reportUnusedFunction]
        count_attempt(engine, credentials.name)
        with Session(engine) as session:
            found = session.scalar(
                select(User).where(func.lower(User.name) == func.lower(credentials.name))
            )
        password_hash = found.password_hash if found else None
        matches = passwords.matches(credentials.password.get_secret_value(), password_hash)
        with Session(engine) as session, session.begin():
            # Only if the password was not changed in the meantime.
            user = found and session.scalar(
                select(User)
                .where(User.id == found.id, User.password_hash == password_hash)
                .with_for_update()
            )
            if not matches or not user:
                raise HTTPException(401, "wrong name or password")
            forget_failures(session, credentials.name)
            start_session(session, user.id, request, response)
            return Account.of(user)

    @router.post("/logout", status_code=204)
    def log_out(login: CurrentLogin, response: Response) -> None:  # pyright: ignore[reportUnusedFunction]
        with Session(engine) as session, session.begin():
            session.execute(delete(LoginSession).where(LoginSession.token_hash == login.token_hash))
        response.delete_cookie(COOKIE)

    @router.post("/password", status_code=204)
    def change_password(change: PasswordChange, login: CurrentLogin) -> None:  # pyright: ignore[reportUnusedFunction]
        """Also logs the user out everywhere else, in case someone else knew the password.

        Whoever has a first password has just used it to log in, so it is not asked for again. But
        the owner knows it, so it cannot stay.
        """
        new = change.new.get_secret_value()
        with Session(engine) as session:
            old_hash = session.scalar(select(User.password_hash).where(User.id == login.user_id))
        if login.account.must_choose_password:
            if passwords.matches(new, old_hash):
                raise HTTPException(409, "the first password")
        else:
            count_attempt(engine, login.account.name)
            current = change.current.get_secret_value() if change.current else ""
            if not passwords.matches(current, old_hash):
                raise HTTPException(403, "wrong password")
        new_hash = passwords.hash(new)
        with Session(engine) as session, session.begin():
            changed = session.scalar(
                update(User)
                # Not if the owner has reset it, or removed the account, in the meantime.
                .where(User.id == login.user_id, User.password_hash == old_hash)
                .values(password_hash=new_hash, must_choose_password=False)
                .returning(User.id)
            )
            if changed is None:
                raise HTTPException(401, "not logged in")
            session.execute(
                delete(LoginSession).where(
                    LoginSession.user_id == login.user_id,
                    LoginSession.token_hash != login.token_hash,
                )
            )
            forget_failures(session, login.account.name)

    return router
