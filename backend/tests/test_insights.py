from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from conftest import Api, Book
from kharcha.demo import load_demo
from kharcha.models import Account, Category, Split, Transaction
from kharcha.services.budgets import budget_status
from kharcha.services.ledger import Invalid
from kharcha.services.recurring import find_recurring
from kharcha.services.reports import by_category, cashflow, financial_year, running_spend


def test_refunds_reduce_spending_and_transfers_are_ignored(book: Book) -> None:
    book.add("2026-03-01", 1000, "Salary")
    book.add("2026-03-02", -300, "Shopping")
    book.add("2026-03-05", 100, "Shopping")
    book.add("2026-03-06", -400, "Transfers")
    book.add("2026-03-07", -50, None)
    book.add("2026-03-08", 20, None)
    [total] = cashflow(book.session, "2026-03", 1)
    assert (total.income_paise, total.spending_paise) == (1020_00, 250_00)


def test_cashflow_includes_empty_months(book: Book) -> None:
    book.add("2026-01-31", -10, "Fees")
    book.add("2026-03-01", -20, "Fees")
    months = cashflow(book.session, "2026-03", 4)
    assert [(m.month, m.spending_paise) for m in months] == [
        ("2025-12", 0), ("2026-01", 1000), ("2026-02", 0), ("2026-03", 2000),
    ]  # fmt: skip


def test_usual_amount_ignores_months_before_records_began(book: Book) -> None:
    book.add("2026-02-03", -100, "Fees")
    book.add("2026-03-10", -300, "Fees")
    [fees] = by_category(book.session, "2026-03", date(2026, 3, 10))
    assert (fees.spending_paise, fees.usual_paise) == (30000, 10000)
    # Half of January says nothing about a whole one.
    book.add("2026-01-15", -900, "Fees")
    [fees] = by_category(book.session, "2026-03", date(2026, 3, 10))
    assert fees.usual_paise == 10000


def test_a_bill_split_within_a_category_is_one_transaction(book: Book) -> None:
    bill = book.add("2026-03-10", -300)
    bill.category_source = "split"
    fees = book.ids["Fees"]
    bill.splits = [Split(category_id=fees, amount_paise=-100_00) for _ in range(3)]
    book.session.flush()
    [found] = by_category(book.session, "2026-03", date(2026, 3, 10))
    assert (found.count, found.spending_paise) == (1, 300_00)


def test_financial_year_runs_from_april_to_march(book: Book) -> None:
    book.add("2025-03-31", -999, "Fees")
    book.add("2025-04-01", -10, "Fees")
    book.add("2026-03-31", -20, "Fees")
    book.add("2026-04-01", -40, "Fees")
    book.add("2026-05-01", -7, None)
    book.add("2026-05-02", 500, "Salary")
    book.add("2026-05-03", -300, "Transfers")
    table = financial_year(book.session, 2026)
    assert (table.months[0], table.months[-1], len(table.months)) == ("2026-04", "2027-03", 12)
    assert [(x.name, x.total_paise, x.previous_paise) for x in table.spending] == [
        ("Fees", 4000, 3000),
        ("Uncategorised", 700, 0),
    ]
    [salary] = table.income
    assert (salary.months[1], salary.total_paise) == (50_000, 50_000)


def test_running_spend_stops_today(book: Book) -> None:
    book.add("2026-02-01", -10, "Fees")
    book.add("2026-02-03", -5, "Fees")
    series = running_spend(book.session, "2026-02", date(2026, 2, 1), date(2026, 2, 3))
    assert series[:4] == [1000, 1000, 1500, None] and len(series) == 28


def test_a_new_limit_leaves_earlier_months_alone(book: Book) -> None:
    book.budget("Fees", "2026-01", 100)
    book.budget("Fees", "2026-03", 200)
    assert book.status("2026-02").limit_paise == 100_00
    assert book.status("2026-04").limit_paise == 200_00
    book.budget("Fees", "2026-05", 0)
    assert budget_status(book.session, "2026-05", date(2026, 12, 31)) == []


def test_rollover_carries_both_ways(book: Book) -> None:
    book.budget("Travel", "2026-01", 100, rollover=True)
    book.add("2026-01-05", -30, "Travel")
    book.add("2026-02-05", -190, "Travel")
    assert book.status("2026-02").carried_paise == 70_00
    march = book.status("2026-03")
    assert (march.carried_paise, march.available_paise) == (-20_00, 80_00)


def test_rollover_starts_when_it_is_switched_on(book: Book) -> None:
    book.add("2026-01-05", -30, "Travel")
    book.budget("Travel", "2026-01", 100)
    book.budget("Travel", "2026-02", 100, rollover=True)
    assert book.status("2026-03").carried_paise == 100_00


def test_months_before_the_records_have_nothing_to_carry(book: Book) -> None:
    book.budget("Travel", "2025-11", 100, rollover=True)
    assert book.status("2026-02").carried_paise == 0
    book.add("2026-01-05", -30, "Travel")
    assert book.status("2026-02").carried_paise == 70_00


def test_a_budget_ends_when_its_category_stops_being_spending(book: Book) -> None:
    book.budget("Travel", "2026-01", 100)
    category = book.session.get(Category, book.ids["Travel"])
    assert category
    category.kind = "transfer"
    book.session.flush()
    assert budget_status(book.session, "2026-01", date(2026, 1, 31)) == []


def test_projection_does_not_multiply_the_rent(book: Book) -> None:
    for month in ("01", "02", "03", "04"):
        book.add(f"2026-{month}-01", -1000, "Rent")
    book.budget("Rent", "2026-04", 1000)
    status = book.status("2026-04", today="2026-04-05")
    assert (status.projected_paise, status.state) == (1000_00, "ok")


def test_projection_adds_what_usually_comes_later(book: Book) -> None:
    for month in ("01", "02", "03"):
        book.add(f"2026-{month}-03", -100, "Groceries")
        book.add(f"2026-{month}-20", -300, "Groceries")
    book.add("2026-04-03", -150, "Groceries")
    book.budget("Groceries", "2026-04", 400)
    status = book.status("2026-04", today="2026-04-10")
    assert (status.projected_paise, status.state) == (450_00, "at_risk")
    # A finished month has nothing left to project.
    assert book.status("2026-04", today="2026-05-10").projected_paise is None


def test_nothing_is_left_to_come_on_the_last_day(book: Book) -> None:
    for day in ("08-01", "08-31", "10-31"):
        book.add(f"2026-{day}", -500, "Groceries")
    book.add("2026-11-30", -100, "Groceries")
    book.budget("Groceries", "2026-11", 300)
    status = book.status("2026-11", today="2026-11-30")
    assert (status.projected_paise, status.state) == (100_00, "ok")


def test_budgets_need_a_spending_category(book: Book) -> None:
    with pytest.raises(Invalid):
        book.budget("Salary", "2026-01", 100)


def test_subscription_with_a_price_rise(book: Book) -> None:
    for month, price in ((1, 199), (2, 199), (3, 249), (4, 249)):
        book.add(date(2026, month, 28), -price, "Entertainment", "Stream")
    [found] = find_recurring(book.session, date(2026, 5, 1))
    assert (found.rhythm, found.active, found.varies) == ("monthly", True, False)
    assert (found.previous_paise, found.changed_on) == (-199_00, date(2026, 3, 28))
    assert found.next_date == date(2026, 5, 28)
    assert found.yearly_paise == -249_00 * 12
    book.add("2026-05-20", -5, "Fees")
    [later] = find_recurring(book.session, date(2026, 5, 20))
    assert later.active
    # Only records from after the day it was due can show that it stopped.
    book.add("2026-06-20", -5, "Fees")
    [later] = find_recurring(book.session, date(2026, 6, 20))
    assert (later.active, later.next_date) == (False, date(2026, 5, 28))


def test_irregular_shopping_is_not_a_subscription(book: Book) -> None:
    day = date(2026, 1, 1)
    for gap in (2, 9, 4, 17, 1, 30, 6):
        day += timedelta(days=gap)
        book.add(day, -100, "Groceries", "Corner shop")
    assert find_recurring(book.session, day) == []


def test_weekly_and_yearly(book: Book) -> None:
    for week in range(5):
        book.add(date(2026, 1, 1) + timedelta(weeks=week), -100, "Health", "Yoga")
    book.add("2025-02-01", -8000, "Insurance", "Insurer")
    book.add("2026-02-01", -8200, "Insurance", "Insurer")
    # Two visits a year apart are not a habit. A bill would have been about the same.
    book.add("2025-01-20", -8000, "Shopping", "Croma")
    book.add("2026-01-22", -13000, "Shopping", "Croma")
    found = {r.merchant: r.rhythm for r in find_recurring(book.session, date(2026, 2, 3))}
    assert found == {"Yoga": "weekly", "Insurer": "yearly"}


def test_demo_balances_agree_with_its_statements(session: Session) -> None:
    load_demo(session, date(2026, 12, 30))
    account = session.scalars(select(Account).where(Account.kind == "bank")).one()
    last = session.scalars(
        select(Transaction)
        .where(Transaction.account_id == account.id)
        .order_by(Transaction.id.desc())
    ).first()
    total = session.scalar(
        select(func.sum(Transaction.amount_paise)).where(Transaction.account_id == account.id)
    )
    assert last and total is not None
    assert last.balance_paise == account.opening_paise + total
    with pytest.raises(Invalid):
        load_demo(session, date(2026, 12, 30))


@pytest.mark.parametrize("today", [date(2026, 2, 28), date(2028, 2, 29), date(2027, 1, 1)])
def test_demo_works_on_awkward_dates(session: Session, today: date) -> None:
    load_demo(session, today)
    assert session.scalar(select(func.max(Transaction.date))) <= today


def test_endpoints(api: Api) -> None:
    bank = api.account()
    api.add(bank, "2026-01-02", "SWIGGY", -5000)
    food = api.categories["Eating out"]
    saved = api.client.put(f"/api/budgets/{food}/2026-01", json={"limit_paise": 4000})
    assert saved.status_code == 204
    [budget] = api.client.get("/api/budgets", params={"month": "2026-01"}).json()
    assert (budget["state"], budget["available_paise"]) == ("over", 4000)
    overview = api.client.get("/api/overview", params={"month": "2026-01"}).json()
    assert overview["merchants"] == [{"merchant": "Swiggy", "spending_paise": 5000, "count": 1}]
    assert len(api.client.get("/api/cashflow?month=2026-01&months=6").json()) == 6
    [line] = api.client.get("/api/years/2025").json()["spending"]
    assert (line["name"], line["months"][9]) == ("Eating out", 5000)
    export = api.client.get("/api/years/2025/export")
    assert "year-2025-26.csv" in export.headers["content-disposition"]
    assert export.text.splitlines()[1].startswith("Spending,Eating out,0.00")
    assert api.client.get("/api/recurring").json() == []
    assert api.client.get("/api/overview?month=2026-13").status_code == 422
