"""Monthly limits, what is left of them, and where the month is heading."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from kharcha.models import Budget, Category, Transaction
from kharcha.months import last_day, month_of, month_range, shift
from kharcha.services.ledger import Invalid, NotFound
from kharcha.services.reports import postings, spending_by_category_month

HISTORY_MONTHS = 3


@dataclass(frozen=True)
class BudgetStatus:
    category_id: int
    name: str
    limit_paise: int
    rollover: bool
    carried_paise: int
    spent_paise: int
    projected_paise: int | None

    @property
    def available_paise(self) -> int:
        """This month's limit plus whatever earlier months left over, or took."""
        return self.limit_paise + self.carried_paise

    @property
    def state(self) -> str:
        if self.spent_paise > self.available_paise:
            return "over"
        if self.projected_paise is not None and self.projected_paise > self.available_paise:
            return "at_risk"
        return "ok"


def set_budget(
    session: Session, category_id: int, month: str, limit_paise: int, rollover: bool
) -> Budget:
    """Set the limit from ``month`` onwards. Earlier months keep the limit they had."""
    category = session.get(Category, category_id)
    if category is None:
        raise NotFound("category")
    if category.kind != "expense":
        raise Invalid("Budgets only apply to spending categories.")
    budget = session.scalar(
        select(Budget).where(Budget.category_id == category_id, Budget.start_month == month)
    )
    if budget is None:
        budget = Budget(category_id=category_id, start_month=month)
        session.add(budget)
    budget.limit_paise, budget.rollover = limit_paise, rollover
    session.flush()
    return budget


def _in_force(history: list[Budget], month: str) -> Budget | None:
    current = [b for b in history if b.start_month <= month]
    return current[-1] if current and current[-1].limit_paise > 0 else None


def _carried(history: list[Budget], spent: dict[str, int], month: str) -> int:
    """Add up what each earlier month left over, starting again wherever rollover was off."""
    carried = 0
    for past in month_range(history[0].start_month, shift(month, -1)):
        budget = _in_force(history, past)
        if budget is None or not budget.rollover:
            carried = 0
        else:
            carried += budget.limit_paise - spent.get(past, 0)
    return carried


def _still_to_come(session: Session, month: str, today: date) -> dict[int, int]:
    """What each category usually costs in the part of the month that is left.

    Multiplying the spend so far by the days remaining would turn rent paid on the 1st into thirty
    rents. Looking at the same stretch of recent months handles bills and daily spending alike.
    """
    first_seen = session.scalar(select(func.min(Transaction.date)))
    totals: defaultdict[int, int] = defaultdict(int)
    months = 0
    for past in month_range(shift(month, -HISTORY_MONTHS), shift(month, -1)):
        end = last_day(past)
        cut = end.replace(day=min(today.day, end.day))
        # A month whose closing days predate the first record would drag the average down.
        if first_seen is None or first_seen > cut:
            continue
        months += 1
        rows = session.execute(
            select(postings.c.category_id, func.sum(-postings.c.amount_paise))
            .where(
                postings.c.category_id.is_not(None),
                postings.c.date > cut,
                postings.c.date <= end,
            )
            .group_by(postings.c.category_id)
        )
        for category_id, amount in rows:
            if category_id is not None:
                totals[category_id] += amount
    return {key: max(0, round(value / months)) for key, value in totals.items()} if months else {}


def budget_status(session: Session, month: str, today: date) -> list[BudgetStatus]:
    histories: defaultdict[int, list[Budget]] = defaultdict(list)
    for budget in session.scalars(select(Budget).order_by(Budget.start_month)):
        histories[budget.category_id].append(budget)
    if not histories:
        return []

    start = min(min(h[0].start_month for h in histories.values()), month)
    spending = spending_by_category_month(session, start, month)
    names = {c.id: c.name for c in session.scalars(select(Category))}
    is_current = month == month_of(today)
    to_come = _still_to_come(session, month, today) if is_current else {}

    result = []
    for category_id, history in histories.items():
        current = _in_force(history, month)
        if current is None:
            continue
        spent = spending.get(category_id, {})
        so_far = spent.get(month, 0)
        result.append(
            BudgetStatus(
                category_id=category_id,
                name=names[category_id],
                limit_paise=current.limit_paise,
                rollover=current.rollover,
                carried_paise=_carried(history, spent, month) if current.rollover else 0,
                spent_paise=so_far,
                projected_paise=so_far + to_come.get(category_id, 0) if is_current else None,
            )
        )
    return sorted(result, key=lambda b: b.name)
