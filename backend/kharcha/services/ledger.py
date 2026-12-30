"""Rules about transactions that more than one service needs."""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Iterable
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from kharcha.categorise import Categoriser, Learner, Line
from kharcha.models import Category, Rule, Split, Transaction
from kharcha.money import format_inr


class NotFound(LookupError):
    """The thing asked for does not exist."""


class Invalid(ValueError):
    """The request cannot be carried out. The message is written for the person."""


def base_key(day: date, amount_paise: int, description: str) -> str:
    squeezed = "".join(ch for ch in description.casefold() if ch.isalnum())
    return f"{day.isoformat()}|{amount_paise}|{squeezed}"


def fingerprint(key: str, occurrence: int) -> str:
    """Identify a statement line by its content.

    Two coffees at the same shop on the same day look identical, so the occurrence number is part
    of the identity. The second coffee in a file matches the second coffee already stored.
    """
    return hashlib.sha256(f"{key}|{occurrence}".encode()).hexdigest()


class Fingerprinter:
    def __init__(self) -> None:
        self._seen: Counter[str] = Counter()

    def next(self, day: date, amount_paise: int, description: str) -> str:
        key = base_key(day, amount_paise, description)
        self._seen[key] += 1
        return fingerprint(key, self._seen[key])


def build_categoriser(session: Session) -> Categoriser:
    """Learn from everything the person or their rules decided, never from earlier guesses."""
    rows = session.execute(
        select(
            Transaction.description,
            Transaction.merchant,
            Transaction.amount_paise,
            Transaction.category_id,
        ).where(
            Transaction.category_source.in_(("manual", "rule")),
            Transaction.category_id.is_not(None),
        )
    )
    examples = [(Line(d, m, a), c) for d, m, a, c in rows if c is not None]
    rules = session.scalars(select(Rule).order_by(Rule.position, Rule.id)).all()
    return Categoriser(rules, Learner(examples))


def apply_categoriser(categoriser: Categoriser, transactions: Iterable[Transaction]) -> int:
    """Fill in categories, leaving manual choices, splits and matched transfers alone."""
    changed = 0
    for item in transactions:
        if item.category_source in ("manual", "transfer", "split"):
            continue
        choice = categoriser.choose(Line(item.description, item.merchant, item.amount_paise))
        category = choice.category_id if choice else None
        source = choice.source if choice else "none"
        changed += item.category_id != category
        item.category_id = category
        item.category_source = source
        item.confidence = choice.confidence if choice else None
    return changed


def recategorise(session: Session) -> int:
    changed = apply_categoriser(build_categoriser(session), session.scalars(select(Transaction)))
    session.flush()
    return changed


def split_transaction(session: Session, item: Transaction, parts: list[tuple[int, int]]) -> None:
    """Divide a transaction into ``(category, paise)`` parts, replacing any earlier split."""
    if len(parts) < 2:
        raise Invalid("A split needs at least two parts.")
    if any(paise == 0 or (paise > 0) != (item.amount_paise > 0) for _, paise in parts):
        raise Invalid("Every part needs an amount in the same direction as the whole.")
    difference = item.amount_paise - sum(paise for _, paise in parts)
    if difference:
        more = "short of" if (difference > 0) == (item.amount_paise > 0) else "more than"
        raise Invalid(f"The parts are {format_inr(abs(difference))} {more} the whole amount.")
    known = set(session.scalars(select(Category.id)))
    if any(category not in known for category, _ in parts):
        raise NotFound("category")
    item.splits = [Split(category_id=category, amount_paise=paise) for category, paise in parts]
    item.category_id, item.category_source, item.confidence = None, "split", None
    session.flush()
