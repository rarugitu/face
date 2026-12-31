"""The accounts of family members (U4), and whether visitors may look without one (U10).

Only the owner gets here, see rights.py. Nobody creates accounts here: family members get theirs at
their first login through iam, and iam decides who may do that.

There is always exactly one owner. Nothing here can change or remove that account, and nothing makes
another one.
"""

from datetime import datetime
from typing import Self

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import Engine, delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from face.database import wait_for_other_changes
from face.ids import Id
from face.tables import Role, User, VisitorAccess


class ListedAccount(BaseModel):
    id: int
    name: str
    role: Role
    created_at: datetime

    @classmethod
    def of(cls, user: User) -> Self:
        return cls(id=user.id, name=user.shown_name, role=user.role, created_at=user.created_at)


class Accounts(BaseModel):
    accounts: list[ListedAccount]  # the owner first, and then by name


class Visitors(BaseModel):
    may_look: bool


def account_routes(engine: Engine) -> APIRouter:
    router = APIRouter(prefix="/api")

    @router.get("/accounts")
    def list_accounts() -> Accounts:  # pyright: ignore[reportUnusedFunction]
        order = (User.role != Role.OWNER, func.lower(User.name))
        with Session(engine) as session:
            users = session.scalars(select(User).order_by(*order))
            return Accounts(accounts=[ListedAccount.of(user) for user in users])

    @router.delete("/accounts/{account_id}", status_code=204)
    def remove(account_id: Id) -> None:  # pyright: ignore[reportUnusedFunction]
        """Forgets who this was, and ends all their logins.

        Their answers and photos stay (P5), but nothing says any more whose they are. Whoever still
        has a role in iam can come back, as somebody new.
        """
        with Session(engine) as session, session.begin():
            wait_for_other_changes(session)  # which may be storing an answer of theirs
            removed = session.scalar(
                delete(User)
                .where(User.id == account_id, User.role == Role.FAMILY)
                .returning(User.id)
            )
            if removed is None:
                if session.get(User, account_id):
                    raise HTTPException(409, "the owner")
                raise HTTPException(404, "no such account")

    @router.put("/visitors", status_code=204)
    def let_visitors_look(visitors: Visitors) -> None:  # pyright: ignore[reportUnusedFunction]
        is_open = {"is_open": visitors.may_look}
        with Session(engine) as session, session.begin():
            session.execute(
                insert(VisitorAccess)
                .values(id=1, **is_open)
                .on_conflict_do_update(index_elements=[VisitorAccess.id], set_=is_open)
            )

    return router
