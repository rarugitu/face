"""The accounts of family members (U4). Only the owner gets here, see rights.py.

The owner sets a first password and passes it on. Whoever logs in with it has to choose another one
before anything else, so that nobody but themselves knows it.

There is always exactly one owner. Nothing here can change or remove that account, and nothing makes
another one.
"""

from datetime import datetime
from typing import Self

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import Engine, delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from face.database import wait_for_other_changes
from face.ids import Id
from face.login import Name, NewPassword, Passwords, forget_failures
from face.tables import LoginSession, Role, User


class NewAccount(BaseModel):
    name: Name
    password: NewPassword


class FirstPassword(BaseModel):
    password: NewPassword


class ListedAccount(BaseModel):
    id: int
    name: str
    role: Role
    must_choose_password: bool  # has not logged in since the owner set the password
    created_at: datetime

    @classmethod
    def of(cls, user: User) -> Self:
        return cls.model_validate(user, from_attributes=True)


class Accounts(BaseModel):
    accounts: list[ListedAccount]  # the owner first, and then by name


def refuse(session: Session, account_id: int) -> HTTPException:
    """Why there is no family account with this number."""
    if session.get(User, account_id):
        return HTTPException(409, "the owner")
    return HTTPException(404, "no such account")


def account_routes(engine: Engine, passwords: Passwords) -> APIRouter:
    router = APIRouter(prefix="/api/accounts")

    @router.get("")
    def list_accounts() -> Accounts:  # pyright: ignore[reportUnusedFunction]
        order = (User.role != Role.OWNER, func.lower(User.name))
        with Session(engine) as session:
            users = session.scalars(select(User).order_by(*order))
            return Accounts(accounts=[ListedAccount.of(user) for user in users])

    @router.post("", status_code=201)
    def create(new: NewAccount) -> ListedAccount:  # pyright: ignore[reportUnusedFunction]
        password_hash = passwords.hash(new.password.get_secret_value())
        with Session(engine) as session, session.begin():
            user = session.scalar(
                insert(User)
                .values(
                    name=new.name,
                    password_hash=password_hash,
                    role=Role.FAMILY,
                    must_choose_password=True,
                )
                .on_conflict_do_nothing()  # capitals do not make another name
                .returning(User)
            )
            if user is None:
                raise HTTPException(409, "name taken")
            forget_failures(session, user.name)
            return ListedAccount.of(user)

    @router.post("/{account_id}/password", status_code=204)
    def reset(account_id: Id, first: FirstPassword) -> None:  # pyright: ignore[reportUnusedFunction]
        """Sets a new first password, and ends all logins of this account."""
        password_hash = passwords.hash(first.password.get_secret_value())
        with Session(engine) as session, session.begin():
            name = session.scalar(
                update(User)
                .where(User.id == account_id, User.role == Role.FAMILY)
                .values(password_hash=password_hash, must_choose_password=True)
                .returning(User.name)
            )
            if name is None:
                raise refuse(session, account_id)
            # After the password, so that nobody can log in with the old one in between.
            session.execute(delete(LoginSession).where(LoginSession.user_id == account_id))
            forget_failures(session, name)

    @router.delete("/{account_id}", status_code=204)
    def remove(account_id: Id) -> None:  # pyright: ignore[reportUnusedFunction]
        """Forgets who this was, and ends all their logins.

        Their answers and photos stay (P5), but nothing says any more whose they are.
        """
        with Session(engine) as session, session.begin():
            wait_for_other_changes(session)  # which may be storing an answer of theirs
            name = session.scalar(
                delete(User)
                .where(User.id == account_id, User.role == Role.FAMILY)
                .returning(User.name)
            )
            if name is None:
                raise refuse(session, account_id)
            forget_failures(session, name)

    return router
