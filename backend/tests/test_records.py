"""What the app says when the last statement is weeks old, which for most people is most days."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, timedelta
from typing import Any

import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st
from sqlalchemy import create_engine, insert
from sqlalchemy.orm import Session

from conftest import Api, Book
from kharcha.defaults import add_defaults
from kharcha.models import Base, Transaction
from kharcha.months import add_months, month_of
from kharcha.services.budgets import budget_status
from kharcha.services.recurring import find_recurring
from kharcha.services.reports import by_category
from kharcha.services.transfers import settle
from kharcha.services.wealth import forecast

DAY = timedelta(days=1)


@pytest.fixture(scope="module")
def empty() -> Iterator[Session]:
    """A database to write in and roll back, as making a new one for every example is slow."""
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        add_defaults(session)
        session.commit()
        yield session
    engine.dispose()


@contextmanager
def scratch(session: Session) -> Iterator[Book]:
    try:
        yield Book(session)
    finally:
        session.rollback()


def steady(book: Book, today: date, bank_ends: date, card_ends: date) -> None:
    """Someone whose days are all alike, on record up to one day at the bank, another on a card."""
    card = book.open("Card", "card")
    bank = (book.account.id, bank_ends)
    plastic = (card.id, card_ends)
    daily = [(-300, "Groceries", "Market", bank), (-200, "Groceries", "Dmart", plastic)]
    monthly = {
        1: (90_000, "Salary", "Employer", bank),
        4: (-25_000, "Rent", "Landlord", bank),
        # The card's bill is paid from the bank, and gets there the day after.
        12: (-6_650, None, "Credit card bill", bank),
        13: (6_650, None, "Payment received", plastic),
        17: (-650, "Entertainment", "Netflix", plastic),
    }
    rows = []
    for back in range(200, -1, -1):
        day = today - back * DAY
        due = [monthly[day.day]] if day.day in monthly else []
        rows += [
            {
                "account_id": account,
                "date": day,
                "description": who,
                "merchant": who,
                "amount_paise": rupees * 100,
                "category_id": category and book.ids[category],
                "category_source": "manual" if category else "none",
                "fingerprint": f"{who}{day}",
            }
            for rupees, category, who, (account, end) in daily + due
            if day <= end
        ]
    book.session.execute(insert(Transaction), rows)
    settle(book.session, today)


# Up to three days are taken to be quiet ones, and more than 45 to mean that an account is closed.
behind = st.sampled_from([0, *range(4, 42)])


def ends(today: date, days: int) -> date:
    """When the records end. The last days of a month may be quiet ones too, so not on those."""
    day = today - days * DAY
    assume(days == 0 or month_of(day + 4 * DAY) == month_of(day))
    return day


@settings(max_examples=60, deadline=None)
@given(st.dates(date(2026, 1, 1), date(2027, 12, 31)), behind, behind)
def test_a_late_statement_does_not_change_the_answer(
    empty: Session, today: date, bank: int, card: int
) -> None:
    assume(bank == card or abs(bank - card) > 3)

    def look(bank_ends: date, card_ends: date) -> tuple[Any, ...]:
        with scratch(empty) as book:
            steady(book, today, bank_ends, card_ends)
            ahead = forecast(empty, today, 60)
            regular = find_recurring(empty, today)
        assert ahead
        # What is due today is the next one, until it is on record.
        due = {
            r.merchant: (r.active, add_months(today, 1) if r.next_date == today else r.next_date)
            for r in regular
        }
        return due, ahead.balances, ahead.events, ahead.lowest_paise

    fresh = look(today, today)
    assert look(ends(today, bank), ends(today, card)) == fresh
    assert [active for active, _ in fresh[0].values()] == [True, True, True]


@settings(max_examples=60, deadline=None)
@given(st.dates(date(2026, 1, 1), date(2027, 12, 31)), behind)
def test_a_late_statement_still_expects_the_whole_month(
    empty: Session, today: date, bank: int
) -> None:
    """Whatever is not on record yet is projected from the same days of the months before."""
    month = month_of(today)
    with scratch(empty) as book:
        steady(book, today, ends(today, bank), today)
        for name in ("Groceries", "Rent"):
            book.budget(name, month, 100_000)
        groceries, rent = (b.projected_paise or 0 for b in budget_status(empty, month, today))
    # 500 a day, in months that differ by three days at most.
    assert 500_00 * 28 <= groceries <= 500_00 * 31
    assert rent == 25_000_00


def test_an_account_out_of_use_does_show_what_stopped(book: Book) -> None:
    """Two months behind the others is not late. The account is no longer used."""
    old = book.open("Old card", "card")
    for month in (1, 2, 3):
        book.add(date(2026, month, 10), -100, "Health", "Gym", old)
    for week in range(12):
        book.add(date(2026, 2, 20) + week * 7 * DAY, -50, "Groceries", "Market")
    gym = {r.merchant: r for r in find_recurring(book.session, date(2026, 4, 20))}["Gym"]
    assert (gym.active, gym.next_date) == (True, date(2026, 5, 10))
    gym = {r.merchant: r for r in find_recurring(book.session, date(2026, 5, 10))}["Gym"]
    assert (gym.active, gym.next_date) == (False, date(2026, 4, 10))


def test_records_can_be_too_old_for_a_forecast(book: Book) -> None:
    for number in range(40):
        book.add(date(2026, 1, 1) + number * DAY, -100, "Groceries")
    late = forecast(book.session, date(2026, 3, 1), 30)
    assert late
    assert (late.guessed_from, late.start_paise) == (date(2026, 2, 10), -100_00 * 60)
    assert forecast(book.session, date(2026, 4, 1), 30) is None


def test_the_line_and_the_average_stop_where_the_records_do(api: Api, session: Session) -> None:
    bank, card, wallet = api.account(), api.account("Card", "card"), api.account("Wallet", "cash")
    for month in ("08", "09", "10"):
        api.add(bank, f"2026-{month}-01", "SHOP", -300, "Groceries")
        api.add(bank, f"2026-{month}-30", "SHOP", -300, "Groceries")
    api.add(card, "2026-10-12", "SHOP", -40, "Groceries")
    api.add(wallet, "2026-10-01", "SHOP", -1, "Groceries")

    overview = api.client.get("/api/overview?month=2026-10").json()
    assert overview["behind"] == [
        {"account": "Card", "known_until": "2026-10-12"},
    ]
    # The bank's month is complete, although nothing was bought on the 31st.
    assert overview["running"][29:] == [641, 641]
    [groceries] = overview["categories"]
    assert groceries["usual_paise"] == 600
    # October lacks half of what the card paid for, so November is not held against it.
    [groceries] = by_category(session, "2026-11", date(2026, 11, 20))
    assert groceries.usual_paise == 600


def test_the_line_starts_where_the_records_do(api: Api) -> None:
    card = api.account("Card", "card")
    for day in ("2026-08-19", "2026-08-25", "2026-09-04"):
        api.add(card, day, "SHOP", -10)
    august = api.client.get("/api/overview?month=2026-08").json()["running"]
    assert august[17:20] == [None, 10, 10] and august[-1] == 20
    september = api.client.get("/api/overview?month=2026-09").json()
    assert september["running_previous"] == august
    assert september["categories"][0]["usual_paise"] is None
    # A first purchase on the 2nd does not make the 1st a day nobody knows about.
    api.add(card, "2026-08-02", "SHOP", -10)
    assert api.client.get("/api/overview?month=2026-08").json()["running"][:2] == [0, 10]
