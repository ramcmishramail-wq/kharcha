"""Finding subscriptions, bills and salaries from their rhythm."""

from __future__ import annotations

import itertools
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from statistics import median

from sqlalchemy import select
from sqlalchemy.orm import Session

from kharcha.models import Category, Transaction
from kharcha.months import add_months
from kharcha.services.records import known_until

# Name, days between payments, how far a gap may stray, payments per year.
RHYTHMS = (
    ("weekly", 7, 1, 52),
    ("monthly", 30, 4, 12),
    ("quarterly", 91, 8, 4),
    ("yearly", 365, 15, 1),
)
MIN_PAYMENTS = 3
MIN_YEARLY_PAYMENTS = 2
# How far amounts may stray from the typical one. Two payments alone have to be nearly the same,
# or any shop visited twice, a year apart, would pass for a subscription.
MAX_SPREAD, MAX_SPREAD_OF_TWO = 1, 0.1


@dataclass(frozen=True)
class Recurring:
    merchant: str
    category: str | None
    rhythm: str
    payments: int
    last_date: date
    last_paise: int
    typical_paise: int
    varies: bool
    previous_paise: int | None
    changed_on: date | None
    next_date: date
    active: bool
    yearly_paise: int
    # The last day on record for the account it was last paid from.
    known_until: date


def _rhythm(days: list[date]) -> tuple[str, int, int, int] | None:
    gaps = [(b - a).days for a, b in itertools.pairwise(days)]
    middle = median(gaps)
    for rhythm in RHYTHMS:
        name, length, slack, _ = rhythm
        needed = MIN_YEARLY_PAYMENTS if name == "yearly" else MIN_PAYMENTS
        if abs(middle - length) > slack or len(days) < needed:
            continue
        # One missed or late payment is forgiven. A shop visited at random fails here.
        steady = sum(abs(gap - length) <= slack for gap in gaps)
        if steady >= len(gaps) * 0.75:
            return rhythm
    return None


def _last_change(items: list[Transaction]) -> tuple[int | None, date | None]:
    """The amount before the latest price change, and the first payment at the new price."""
    for before, after in itertools.pairwise(reversed(items)):
        if after.amount_paise != before.amount_paise:
            return after.amount_paise, before.date
    return None, None


def next_due(last: date, rhythm: str, times: int = 1) -> date:
    """The date of a coming payment, counted from the last one so that the 31st stays the 31st."""
    if rhythm == "weekly":
        return last + timedelta(days=7 * times)
    return add_months(last, {"monthly": 1, "quarterly": 3, "yearly": 12}[rhythm] * times)


def find_recurring(session: Session, today: date) -> list[Recurring]:
    """Payments to one merchant at regular intervals and for similar amounts.

    One counts as stopped only if the records go well past the day it was due. Where they end
    before that day it was most likely paid, and the date after today is the next one.
    """
    ends = known_until(session, today)
    groups: defaultdict[tuple[str, bool], list[Transaction]] = defaultdict(list)
    rows = session.scalars(
        select(Transaction)
        .outerjoin(Category, Transaction.category_id == Category.id)
        .where((Category.kind != "transfer") | Transaction.category_id.is_(None))
        .order_by(Transaction.date, Transaction.id)
    )
    for item in rows:
        groups[item.merchant, item.amount_paise > 0].append(item)

    found = []
    for (merchant, _), items in groups.items():
        if len(items) < MIN_YEARLY_PAYMENTS:
            continue
        rhythm = _rhythm([item.date for item in items])
        if rhythm is None:
            continue
        name, _, slack, per_year = rhythm
        amounts = [item.amount_paise for item in items]
        typical = round(median(amounts))
        spread = max(abs(a - typical) for a in amounts) / abs(typical)
        if spread > (MAX_SPREAD if len(items) >= MIN_PAYMENTS else MAX_SPREAD_OF_TWO):
            continue
        last = items[-1]
        varies = len(set(amounts)) > max(2, len(amounts) // 4)
        previous, changed_on = (None, None) if varies else _last_change(items)
        due = next_due(last.date, name)
        known = ends.get(last.account_id, today)
        active = known <= due + timedelta(days=slack * 2)
        step = 1
        while active and known < due < today:
            step += 1
            due = next_due(last.date, name, step)
        found.append(
            Recurring(
                merchant=merchant,
                category=last.category.name if last.category else None,
                rhythm=name,
                payments=len(items),
                last_date=last.date,
                last_paise=last.amount_paise,
                typical_paise=typical,
                varies=varies,
                previous_paise=previous,
                changed_on=changed_on,
                next_date=due,
                active=active,
                yearly_paise=(typical if varies else last.amount_paise) * per_year,
                known_until=known,
            )
        )
    return sorted(found, key=lambda r: (not r.active, r.yearly_paise))
