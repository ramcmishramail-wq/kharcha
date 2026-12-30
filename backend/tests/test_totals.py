"""Every total, compared with one added up the slow way.

The app works its figures out in SQL. Here the same figures come from plain loops over the list of
transactions, which is dull enough to be obviously right.
"""

from __future__ import annotations

import csv
import io
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from kharcha.api.ledger import export_transactions, list_transactions
from kharcha.defaults import add_defaults
from kharcha.models import Account, Base, Category, Split, Transaction
from kharcha.months import last_day, month_of, month_range, shift
from kharcha.services.budgets import budget_status, set_budget
from kharcha.services.reports import (
    by_category,
    cashflow,
    financial_year,
    running_spend,
    top_merchants,
)
from kharcha.services.wealth import net_worth

FIRST, LAST = date(2025, 11, 1), date(2026, 5, 31)
MONTHS = list(month_range(month_of(FIRST), month_of(LAST)))
KINDS = {
    "Groceries": "expense",
    "Travel": "expense",
    "Salary": "income",
    "Transfers": "transfer",
    None: None,
}
NAMED = [name for name in KINDS if name]
ACCOUNTS = ("bank", "card")


@dataclass(frozen=True)
class Move:
    account: int
    day: date
    payee: str
    # More than one part makes it a split. A split has no part without a category.
    parts: tuple[tuple[str | None, int], ...]

    @property
    def paise(self) -> int:
        return sum(paise for _, paise in self.parts)


def _signed(whole: st.SearchStrategy[int]) -> st.SearchStrategy[int]:
    return st.tuples(whole, st.sampled_from([-1, 1])).map(lambda pair: pair[0] * pair[1])


@st.composite
def moves(draw: st.DrawFn) -> Move:
    sign = draw(st.sampled_from([-1, 1]))
    size = st.integers(1, 10**6)
    single = st.tuples(st.tuples(st.sampled_from(list(KINDS)), size))
    several = st.lists(st.tuples(st.sampled_from(NAMED), size), min_size=2, max_size=4).map(tuple)
    parts = draw(single | several)
    return Move(
        draw(st.integers(0, 1)),
        draw(st.dates(FIRST, LAST)),
        draw(st.sampled_from(["Dmart", "Uber", "Ravi"])),
        tuple((name, sign * paise) for name, paise in parts),
    )


@pytest.fixture(scope="module")
def empty() -> Iterator[Session]:
    engine = create_engine("sqlite://", poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        add_defaults(session)
        session.commit()
        yield session
    engine.dispose()


def spent(move: Move, name: str | None, paise: int) -> int:
    counts = KINDS[name] == "expense" or (name is None and paise < 0)
    return -paise if counts else 0


def earned(move: Move, name: str | None, paise: int) -> int:
    on_card = ACCOUNTS[move.account] == "card"
    counts = KINDS[name] == "income" or (name is None and paise > 0 and not on_card)
    return paise if counts else 0


@settings(max_examples=150, deadline=None)
@given(
    st.lists(moves(), max_size=30),
    st.sampled_from(MONTHS),
    st.tuples(st.integers(-(10**6), 10**6), st.integers(-(10**6), 10**6)),
)
def test_every_total_is_the_sum_of_its_transactions(
    empty: Session, book: list[Move], month: str, openings: tuple[int, int]
) -> None:
    ids = {category.name: category.id for category in empty.scalars(select(Category))}
    try:
        accounts = [
            Account(name=kind, kind=kind, opening_paise=paise)
            for kind, paise in zip(ACCOUNTS, openings, strict=True)
        ]
        empty.add_all(accounts)
        empty.flush()
        for number, move in enumerate(book):
            split = len(move.parts) > 1
            name = move.parts[0][0]
            empty.add(
                Transaction(
                    account_id=accounts[move.account].id,
                    date=move.day,
                    description=move.payee,
                    merchant=move.payee,
                    amount_paise=move.paise,
                    category_id=ids[name] if name and not split else None,
                    category_source="split" if split else "manual" if name else "none",
                    fingerprint=str(number),
                    splits=[
                        Split(category_id=ids[part], amount_paise=paise)
                        for part, paise in move.parts
                        if split and part
                    ],
                )
            )
        empty.flush()
        _compare(empty, book, month, ids, openings)
    finally:
        empty.rollback()


def _compare(
    session: Session, book: list[Move], month: str, ids: dict[str, int], openings: tuple[int, int]
) -> None:
    parts = [(move, name, paise) for move in book for name, paise in move.parts]
    here = [(move, name, paise) for move, name, paise in parts if month_of(move.day) == month]

    # Month by month.
    flows = cashflow(session, MONTHS[-1], len(MONTHS))
    assert [(f.month, f.income_paise, f.spending_paise) for f in flows] == [
        (
            wanted,
            sum(
                earned(move, name, paise)
                for move, name, paise in parts
                if month_of(move.day) == wanted
            ),
            sum(
                spent(move, name, paise)
                for move, name, paise in parts
                if month_of(move.day) == wanted
            ),
        )
        for wanted in MONTHS
    ]

    # The categories, payees and days of one month each add up to that month.
    found = {c.name: c for c in by_category(session, month, LAST)}
    for name in ("Groceries", "Travel", None):
        expected = sum(spent(move, n, paise) for move, n, paise in here if n == name)
        shown = found.pop(name or "Uncategorised", None)
        assert (shown.spending_paise if shown else 0) == expected
        touched = {id(move) for move, n, paise in here if n == name and spent(move, n, paise)}
        assert (shown.count if shown else 0) == len(touched)
    assert found == {}
    payees: defaultdict[str, int] = defaultdict(int)
    for move, name, paise in here:
        payees[move.payee] += spent(move, name, paise)
    assert {m.merchant: m.spending_paise for m in top_merchants(session, month)} == {
        payee: paise for payee, paise in payees.items() if paise > 0
    }
    assert running_spend(session, month, FIRST, LAST) == [
        sum(spent(move, name, paise) for move, name, paise in here if move.day.day <= day)
        for day in range(1, last_day(month).day + 1)
    ]

    # The list and the download say the same as the overview, also for one category of a split.
    for name in (None, *NAMED):
        category = str(ids[name]) if name else None
        amounts = [
            sum(paise for part, paise in move.parts if name in (None, part))
            for move in book
            if month_of(move.day) == month and (name is None or name in dict(move.parts))
        ]
        page = list_transactions(session, category=category, month=month)
        assert (page.total, page.money_in_paise, page.money_out_paise) == (
            len(amounts),
            sum(paise for paise in amounts if paise > 0),
            -sum(paise for paise in amounts if paise < 0),
        )
        export = export_transactions(session, category=category, month=month).body
        rows = csv.DictReader(io.StringIO(bytes(export).decode("utf-8-sig")))
        assert sum(round(float(row["Amount"]) * 100) for row in rows) == sum(amounts)

    # The financial year, next to the one before.
    table = financial_year(session, 2025)
    for lines, counted in ((table.income, earned), (table.spending, spent)):
        for line in lines:
            name = None if line.name == "Uncategorised" else line.name
            assert line.months == [
                sum(
                    counted(m, n, p) for m, n, p in parts if n == name and month_of(m.day) == wanted
                )
                for wanted in table.months
            ]
            assert (line.total_paise, line.previous_paise) == (sum(line.months), 0)
        assert sum(line.total_paise for line in lines) == sum(
            counted(move, name, paise)
            for move, name, paise in parts
            if month_of(move.day) < "2026-04"
        )

    # What a budget has left goes on to the next month.
    set_budget(session, ids["Groceries"], MONTHS[0], 5000, True)
    since = min((month_of(move.day) for move in book), default=month)
    [budget] = budget_status(session, month, last_day(MONTHS[-1]))
    groceries = [(move, paise) for move, name, paise in parts if name == "Groceries"]
    before = [m for m in month_range(since, shift(month, -1)) if m < month]
    assert budget.spent_paise == -sum(p for move, p in groceries if month_of(move.day) == month)
    assert budget.carried_paise == 5000 * len(before) + sum(
        paise for move, paise in groceries if month_of(move.day) < month
    )

    # Net worth at the end of the month.
    [worth] = net_worth(session, month, 1, LAST)
    balances = []
    for number, opening in enumerate(openings):
        known = [move for move in book if move.account == number and move.day <= last_day(month)]
        # An account counts from its first transaction, or from now if it has none at all.
        used = any(move.account == number for move in book)
        if known or (not used and month == month_of(LAST)):
            balances.append(opening + sum(move.paise for move in known))
    assert worth.owned_paise == sum(balance for balance in balances if balance > 0)
    assert worth.owed_paise == -sum(balance for balance in balances if balance < 0)
