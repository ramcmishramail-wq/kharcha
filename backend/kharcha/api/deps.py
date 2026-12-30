from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Request
from pydantic import StringConstraints
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from kharcha.models import Account, Category, Goal, Holding
from kharcha.services.ledger import Invalid, NotFound


def get_session(request: Request) -> Iterator[Session]:
    """One transaction per request: saved if it succeeds, undone if anything raises."""
    with request.app.state.sessions.begin() as session:
        yield session


Db = Annotated[Session, Depends(get_session, scope="function")]
Month = Annotated[str, StringConstraints(pattern=r"^(19|20)\d{2}-(0[1-9]|1[0-2])$")]


def get_or_404[T](session: Session, model: type[T], key: int, name: str) -> T:
    found = session.get(model, key)
    if found is None:
        raise NotFound(name)
    return found


def name_is_free(
    session: Session,
    model: type[Account | Category | Goal | Holding],
    name: str,
    own_id: int | None = None,
) -> None:
    clash = session.scalar(select(model.id).where(func.lower(model.name) == name.lower()))
    if clash is not None and clash != own_id:
        raise Invalid(f"There is already one called {name}.")
