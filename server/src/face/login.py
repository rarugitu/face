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
from itertools import count
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field, SecretStr, StringConstraints
from sqlalchemy import Engine, delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from face.iam import Iam, LoginError, Person, Problem, Visit
from face.rights import Who, who_may
from face.settings import Settings
from face.tables import (
    FailedLogin,
    HelperAttempt,
    HelperLogin,
    LoginSession,
    Role,
    User,
    VisitorAccess,
)

COOKIE = "face_session"
SESSION_LENGTH = timedelta(days=30)
# Shorter, because only a new login shows whether iam still lets this person in.
IAM_SESSION_LENGTH = timedelta(days=7)
VISIT_COOKIE = "face_iam"  # for the way to iam and back
BACK = "/api/login/iam/back"
VISIT_LENGTH = 10 * 60  # seconds. iam does not wait longer either.
# Where someone can go after logging in through iam, besides the first page. Never an address that
# comes from outside.
Page = Literal["help-scan"]
PAGES: dict[str, str] = {"help-scan": "/help-scan"}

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
    current: Password
    new: NewPassword


class Account(BaseModel):
    name: str
    role: Role

    @classmethod
    def of(cls, user: User) -> Self:
        return cls(name=user.shown_name, role=user.role)


class SessionState(BaseModel):
    needs_setup: bool  # there is no owner yet
    account: Account | None
    iam: str | None  # its name on the internet, if people can log in there
    visitors_may_look: bool


class LoggedOut(BaseModel):
    next: str | None  # where the browser has to go to log out of iam too


@dataclass(frozen=True)
class Login:
    """Who is making a request."""

    user_id: int
    account: Account
    token_hash: bytes
    through_iam: bool  # and not with the password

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
        found = session.execute(
            select(User, LoginSession.iam_token)
            .join(LoginSession)
            .where(LoginSession.token_hash == token_hash, LoginSession.expires_at > func.now())
        ).one_or_none()
        if found is None:
            return None
        user, iam_token = found
        return Login(user.id, Account.of(user), token_hash, through_iam=iam_token is not None)


def helper_token(request: Request) -> str:
    kind, _, token = request.headers.get("authorization", "").partition(" ")
    return token if kind == "Bearer" else ""


def is_helper(engine: Engine, request: Request) -> bool:
    """Whether this comes from a command that the owner allowed to help with scanning."""
    token = helper_token(request)
    if not token:
        return False
    known = select(HelperLogin.id).where(
        HelperLogin.token_hash == hash_token(token), HelperLogin.expires_at > func.now()
    )
    with Session(engine) as session:
        return session.scalar(known) is not None


def visitors_may_look(engine: Engine) -> bool:
    with Session(engine) as session:
        return bool(session.scalar(select(VisitorAccess.is_open)))


def current_login(request: Request) -> Login:
    """For routes that need to know who is asking. The guard has already checked the login."""
    return request.state.login


def login_or_visitor(request: Request) -> Login | None:
    """The same for routes that visitors may use. None for a visitor."""
    return getattr(request.state, "login", None)


CurrentLogin = Annotated[Login, Depends(current_login)]
LoginOrVisitor = Annotated[Login | None, Depends(login_or_visitor)]


def make_guard(engine: Engine):
    def guard(request: Request) -> None:
        who = who_may(request.method, getattr(request.scope.get("route"), "path", None))
        if who is Who.ANYONE:
            return
        if who is Who.HELPER:
            if not is_helper(engine, request):
                raise HTTPException(401, "not logged in")
            return
        login = find_login(engine, request)
        if login is None:
            if who is Who.VISITOR and visitors_may_look(engine):
                return
            raise HTTPException(401, "not logged in")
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


def start_session(
    session: Session,
    user_id: int,
    response: Response,
    *,
    secure: bool,
    iam_token: str | None = None,
) -> None:
    token = secrets.token_urlsafe(32)
    length = IAM_SESSION_LENGTH if iam_token else SESSION_LENGTH
    session.execute(delete(LoginSession).where(LoginSession.expires_at <= func.now()))
    session.add(
        LoginSession(
            token_hash=hash_token(token),
            user_id=user_id,
            expires_at=func.now() + length,
            iam_token=iam_token,
        )
    )
    response.set_cookie(
        COOKIE,
        token,
        max_age=int(length.total_seconds()),
        httponly=True,
        samesite="lax",
        secure=secure,
    )


def has_users(session: Session) -> bool:
    return session.scalar(select(User.id).limit(1)) is not None


def find_or_add(session: Session, person: Person) -> int:
    """The account of someone who comes from iam. Family members get one at their first login.

    There is only one owner account. Whoever has that role in iam uses it, and it shows their name
    there too.
    """
    owner = session.scalar(select(User.id).where(User.role == Role.OWNER))
    if owner is None:  # it has to come first, because /api/setup only works without any account
        raise LoginError(Problem.FAILED)
    if person.role is Role.OWNER:
        session.execute(update(User).where(User.id == owner).values(iam_name=person.name))
        return owner
    known = select(User.id).where(User.iam_id == person.iam_id)
    for number in count(1):
        if found := session.scalar(known):
            return found
        # The owner chose a name freely, and iam gives the name of a removed person away again.
        name = person.name if number == 1 else f"{person.name} {number}"
        session.execute(
            insert(User)
            .values(name=name, role=Role.FAMILY, iam_id=person.iam_id)
            .on_conflict_do_nothing()
        )
    raise AssertionError


def login_routes(engine: Engine, passwords: Passwords, settings: Settings) -> APIRouter:
    router = APIRouter(prefix="/api")
    iam = Iam(settings.iam_address, settings.iam_client) if settings.iam_address else None

    def is_secure(request: Request) -> bool:
        """On the Mac the app has no HTTPS, and Safari would then refuse a secure cookie."""
        return (settings.address or str(request.base_url)).startswith("https:")

    def own_address(request: Request) -> str:
        """As iam knows it. It does not take "localhost" for the same as 127.0.0.1."""
        here = str(request.base_url).rstrip("/")
        return settings.address or here.replace("://localhost", "://127.0.0.1", 1)

    @router.get("/session")
    def session_state(request: Request) -> SessionState:  # pyright: ignore[reportUnusedFunction]
        login = find_login(engine, request)
        with Session(engine) as session:
            return SessionState(
                needs_setup=not has_users(session),
                account=login.account if login else None,
                iam=iam.host if iam else None,
                visitors_may_look=visitors_may_look(engine),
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
            start_session(session, user.id, response, secure=is_secure(request))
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
            start_session(session, user.id, response, secure=is_secure(request))
            return Account.of(user)

    @router.get("/login/iam")
    def go_to_iam(request: Request, to: Page | None = None) -> Response:  # pyright: ignore[reportUnusedFunction]
        if iam is None:
            raise HTTPException(404, "not set up")
        address = own_address(request)
        if urlsplit(address).netloc != request.url.netloc:
            # The cookies have to belong to the address that iam leads back to.
            return RedirectResponse(f"{address}/api/login/iam{f'?to={to}' if to else ''}", 303)
        visit = Visit.new()
        try:
            way = iam.way_there(visit, f"{address}{BACK}")
        except LoginError as failure:
            return RedirectResponse(f"/login?problem={failure.problem}", 303)
        response = RedirectResponse(way, 303)
        response.set_cookie(
            VISIT_COOKIE,
            f"{visit}~{to or ''}",
            max_age=VISIT_LENGTH,
            path=BACK,
            httponly=True,
            samesite="lax",
            secure=is_secure(request),
        )
        return response

    @router.get("/login/iam/back")
    def come_back(request: Request) -> Response:  # pyright: ignore[reportUnusedFunction]
        """iam sends the browser here. Whatever happens, the code leaves the address at once."""
        if iam is None:
            raise HTTPException(404, "not set up")
        cookie, _, to = request.cookies.get(VISIT_COOKIE, "").partition("~")
        response = RedirectResponse(PAGES.get(to, "/"), 303)
        try:
            visit = Visit.read(cookie)
            back = f"{own_address(request)}{BACK}"
            person = iam.arrive(visit, dict(request.query_params), back)
            with Session(engine) as session, session.begin():
                user_id = find_or_add(session, person)
                start_session(
                    session,
                    user_id,
                    response,
                    secure=is_secure(request),
                    iam_token=person.token,
                )
        except LoginError as failure:
            response = RedirectResponse(f"/login?problem={failure.problem}", 303)
        response.delete_cookie(VISIT_COOKIE, path=BACK)  # each one is good for one try
        return response

    @router.post("/logout")
    def log_out(login: CurrentLogin, request: Request, response: Response) -> LoggedOut:  # pyright: ignore[reportUnusedFunction]
        with Session(engine) as session, session.begin():
            iam_token = session.scalar(
                delete(LoginSession)
                .where(LoginSession.token_hash == login.token_hash)
                .returning(LoginSession.iam_token)
            )
        response.delete_cookie(COOKIE)
        if iam is None or iam_token is None:
            return LoggedOut(next=None)
        # Otherwise the next person at this computer would be logged in with one click.
        return LoggedOut(next=iam.way_out(iam_token, f"{own_address(request)}/login"))

    @router.post("/password", status_code=204)
    def change_password(change: PasswordChange, login: CurrentLogin) -> None:  # pyright: ignore[reportUnusedFunction]
        """Only the first account has one.

        Also logs the owner out everywhere else, in case someone else knew the password. That
        includes the commands that help with scanning.
        """
        with Session(engine) as session:
            name, old_hash = session.execute(
                select(User.name, User.password_hash).where(User.id == login.user_id)
            ).one_or_none() or ("", None)
        count_attempt(engine, name)
        if not passwords.matches(change.current.get_secret_value(), old_hash):
            raise HTTPException(403, "wrong password")
        new_hash = passwords.hash(change.new.get_secret_value())
        with Session(engine) as session, session.begin():
            changed = session.scalar(
                update(User)
                # Not if another change was quicker.
                .where(User.id == login.user_id, User.password_hash == old_hash)
                .values(password_hash=new_hash)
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
            for helpers in (HelperLogin, HelperAttempt):
                session.execute(delete(helpers).where(helpers.user_id == login.user_id))
            forget_failures(session, name)

    return router
