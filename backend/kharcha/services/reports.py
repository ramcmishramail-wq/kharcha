"""Totals, trends and comparisons.

Spending is money out in expense categories less refunds back into them. Transfers count as
neither spending nor income. A row with no category counts by the direction of the money, except
that money arriving on a card is never income. It is the bill being paid, or a refund.

Queries read ``postings`` rather than the transactions table, so that a split transaction counts
under each of its categories.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import ColumnElement, and_, case, func, not_, or_, select, union_all
from sqlalchemy.orm import Session

from kharcha.models import Account, Category, Split, Transaction
from kharcha.months import first_day, last_day, month_range, shift
from kharcha.services.records import recorded_in_full

postings = union_all(
    select(
        Transaction.id,
        Transaction.account_id,
        Transaction.date,
        Transaction.merchant,
        Transaction.category_id,
        Transaction.amount_paise,
    ).where(Transaction.category_source != "split"),
    select(
        Transaction.id,
        Transaction.account_id,
        Transaction.date,
        Transaction.merchant,
        Split.category_id,
        Split.amount_paise,
    ).join(Split, Split.transaction_id == Transaction.id),
).subquery("postings")
_p = postings

_month = func.strftime("%Y-%m", _p.c.date)

IS_SPENDING: ColumnElement[bool] = or_(
    Category.kind == "expense",
    and_(_p.c.category_id.is_(None), _p.c.amount_paise < 0),
)
_ON_CARD = _p.c.account_id.in_(select(Account.id).where(Account.kind == "card"))
IS_INCOME: ColumnElement[bool] = or_(
    Category.kind == "income",
    and_(_p.c.category_id.is_(None), _p.c.amount_paise > 0, not_(_ON_CARD)),
)
_spent = func.coalesce(func.sum(case((IS_SPENDING, -_p.c.amount_paise), else_=0)), 0)
_earned = func.coalesce(func.sum(case((IS_INCOME, _p.c.amount_paise), else_=0)), 0)


@dataclass(frozen=True)
class MonthTotal:
    month: str
    income_paise: int
    spending_paise: int

    @property
    def net_paise(self) -> int:
        return self.income_paise - self.spending_paise


@dataclass(frozen=True)
class CategoryTotal:
    category_id: int | None
    name: str
    spending_paise: int
    count: int
    usual_paise: int | None


@dataclass(frozen=True)
class MerchantTotal:
    merchant: str
    spending_paise: int
    count: int


def _between(start: date, end: date) -> ColumnElement[bool]:
    return _p.c.date.between(start, end)


def cashflow(session: Session, end_month: str, months: int) -> list[MonthTotal]:
    """One entry per month, including the months where nothing happened."""
    start_month = shift(end_month, 1 - months)
    rows = session.execute(
        select(_month, _earned, _spent)
        .outerjoin(Category, _p.c.category_id == Category.id)
        .where(_between(first_day(start_month), last_day(end_month)))
        .group_by(_month)
    )
    found = {month: (earned, spent) for month, earned, spent in rows}
    return [
        MonthTotal(month, *found.get(month, (0, 0)))
        for month in month_range(start_month, end_month)
    ]


def spending_by_category_month(
    session: Session, start_month: str, end_month: str
) -> dict[int | None, dict[str, int]]:
    rows = session.execute(
        select(_p.c.category_id, _month, _spent)
        .outerjoin(Category, _p.c.category_id == Category.id)
        .where(IS_SPENDING, _between(first_day(start_month), last_day(end_month)))
        .group_by(_p.c.category_id, _month)
    )
    result: dict[int | None, dict[str, int]] = defaultdict(dict)
    for category_id, month, spent in rows:
        result[category_id][month] = spent
    return result


def first_month(session: Session) -> str | None:
    earliest = session.scalar(select(func.min(Transaction.date)))
    return f"{earliest:%Y-%m}" if earliest else None


def by_category(session: Session, month: str, today: date, history: int = 3) -> list[CategoryTotal]:
    """Spending per category, with the average of the full months before it for comparison."""
    past = recorded_in_full(session, shift(month, -1), history, today)
    totals = spending_by_category_month(session, past[0] if past else month, month)
    counts: dict[int | None, int] = {
        category_id: count
        for category_id, count in session.execute(
            select(_p.c.category_id, func.count(_p.c.id.distinct()))
            .outerjoin(Category, _p.c.category_id == Category.id)
            .where(IS_SPENDING, _between(first_day(month), last_day(month)))
            .group_by(_p.c.category_id)
        )
    }
    names = {c.id: c.name for c in session.scalars(select(Category))}
    result = [
        CategoryTotal(
            category_id=category_id,
            name=names[category_id] if category_id is not None else "Uncategorised",
            spending_paise=months.get(month, 0),
            count=counts.get(category_id, 0),
            usual_paise=(round(sum(months.get(m, 0) for m in past) / len(past)) if past else None),
        )
        for category_id, months in totals.items()
        if month in months or any(months.values())
    ]
    return sorted(result, key=lambda c: (-c.spending_paise, c.name))


def top_merchants(session: Session, month: str, limit: int = 8) -> list[MerchantTotal]:
    rows = session.execute(
        select(_p.c.merchant, _spent, func.count(_p.c.id.distinct()))
        .outerjoin(Category, _p.c.category_id == Category.id)
        .where(IS_SPENDING, _between(first_day(month), last_day(month)))
        .group_by(_p.c.merchant)
        .having(_spent > 0)
        .order_by(_spent.desc(), _p.c.merchant)
        .limit(limit)
    )
    return [MerchantTotal(*row) for row in rows]


def running_spend(session: Session, month: str, since: date, until: date) -> list[int | None]:
    """Spending so far on each day of the month. Days outside the records are ``None``."""
    end = last_day(month)
    daily: dict[date, int] = {
        day: spent
        for day, spent in session.execute(
            select(_p.c.date, _spent)
            .outerjoin(Category, _p.c.category_id == Category.id)
            .where(IS_SPENDING, _between(first_day(month), end))
            .group_by(_p.c.date)
        )
    }
    total = 0
    series: list[int | None] = []
    for number in range(1, end.day + 1):
        day = end.replace(day=number)
        total += daily.get(day, 0)
        series.append(total if since <= day <= until else None)
    return series


@dataclass(frozen=True)
class YearLine:
    category_id: int | None
    name: str
    months: list[int]
    total_paise: int
    previous_paise: int


@dataclass(frozen=True)
class YearTable:
    months: list[str]
    income: list[YearLine]
    spending: list[YearLine]


def financial_year(session: Session, year: int) -> YearTable:
    """April of ``year`` to the March after it, by category, with the year before for comparison."""
    start = f"{year:04d}-04"
    months = list(month_range(start, shift(start, 11)))
    before = shift(start, -12)
    names = {c.id: c.name for c in session.scalars(select(Category))}

    def lines(amount: ColumnElement[int], which: ColumnElement[bool]) -> list[YearLine]:
        rows = session.execute(
            select(_p.c.category_id, _month, amount)
            .outerjoin(Category, _p.c.category_id == Category.id)
            .where(which, _between(first_day(before), last_day(months[-1])))
            .group_by(_p.c.category_id, _month)
        )
        found: dict[int | None, dict[str, int]] = defaultdict(dict)
        for category_id, month, paise in rows:
            found[category_id][month] = paise
        result = []
        for category_id, by_month in found.items():
            values = [by_month.get(month, 0) for month in months]
            earlier = sum(paise for month, paise in by_month.items() if month < start)
            name = names[category_id] if category_id is not None else "Uncategorised"
            if any(values) or earlier:
                result.append(YearLine(category_id, name, values, sum(values), earlier))
        return sorted(result, key=lambda line: (-line.total_paise, line.name))

    return YearTable(months, lines(_earned, IS_INCOME), lines(_spent, IS_SPENDING))


def account_balances(session: Session) -> list[dict[str, Any]]:
    """Balance per account: the opening figure plus everything recorded since."""
    rows = session.execute(
        select(
            Account,
            func.coalesce(func.sum(Transaction.amount_paise), 0),
            func.count(Transaction.id),
            func.max(Transaction.date),
        )
        .outerjoin(Transaction, Transaction.account_id == Account.id)
        .group_by(Account.id)
        .order_by(Account.id)
    )
    return [
        {
            "id": account.id,
            "name": account.name,
            "kind": account.kind,
            "opening_paise": account.opening_paise,
            "balance_paise": account.opening_paise + total,
            "transactions": count,
            "last_date": latest,
        }
        for account, total, count, latest in rows
    ]
