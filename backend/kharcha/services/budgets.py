"""Monthly limits, what is left of them, and where the month is heading."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from kharcha.models import Budget, Category, Transaction
from kharcha.months import first_day, last_day, month_of, month_range, shift
from kharcha.services.ledger import Invalid, NotFound
from kharcha.services.records import QUIET, known_until
from kharcha.services.reports import first_month, postings, spending_by_category_month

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


def _carried(history: list[Budget], spent: dict[str, int], since: str, month: str) -> int:
    """Add up what each earlier month left over, starting again wherever rollover was off.

    Months before ``since``, the first on record, left nothing over. Nobody knows what they cost.
    """
    carried = 0
    for past in month_range(max(history[0].start_month, since), shift(month, -1)):
        budget = _in_force(history, past)
        if budget is None or not budget.rollover:
            carried = 0
        else:
            carried += budget.limit_paise - spent.get(past, 0)
    return carried


def _still_to_come(session: Session, month: str, today: date) -> dict[int, int]:
    """What each category usually costs in the part of the month that is not on record yet.

    Multiplying the spend so far by the days remaining would turn rent paid on the 1st into thirty
    rents. Looking at the same stretch of recent months handles bills and daily spending alike.
    Each account is looked at by itself, as the card's statement can be weeks behind the bank's.
    """
    before = list(month_range(shift(month, -HISTORY_MONTHS), shift(month, -1)))
    firsts = {
        account: day
        for account, day in session.execute(
            select(Transaction.account_id, func.min(Transaction.date)).group_by(
                Transaction.account_id
            )
        )
    }
    earlier = session.execute(
        select(
            postings.c.account_id,
            postings.c.date,
            postings.c.category_id,
            postings.c.amount_paise,
        ).where(
            postings.c.category_id.is_not(None),
            postings.c.date.between(first_day(before[0]), last_day(before[-1])),
        )
    ).all()
    usual: defaultdict[int, float] = defaultdict(float)
    for account, known in known_until(session, today).items():
        if known >= last_day(month):
            # Without this, the 31st of longer months would still be to come on the 30th.
            continue
        days = max(0, (known - first_day(month)).days + 1)
        stretches = []
        for past in before:
            end = last_day(past)
            cut = min(first_day(past) + timedelta(days=days - 1), end)
            # A month that is only partly on record would drag the average down.
            if firsts[account] <= cut + QUIET and end <= known:
                stretches.append((cut, end))
        for of, day, category_id, amount in earlier:
            if of == account and any(cut < day <= end for cut, end in stretches):
                usual[category_id] -= amount / len(stretches)
    return {category_id: max(0, round(amount)) for category_id, amount in usual.items()}


def budget_status(session: Session, month: str, today: date) -> list[BudgetStatus]:
    histories: defaultdict[int, list[Budget]] = defaultdict(list)
    for budget in session.scalars(select(Budget).order_by(Budget.start_month)):
        histories[budget.category_id].append(budget)
    if not histories:
        return []

    start = min(min(h[0].start_month for h in histories.values()), month)
    spending = spending_by_category_month(session, start, month)
    names = {
        c.id: c.name for c in session.scalars(select(Category).where(Category.kind == "expense"))
    }
    since = first_month(session) or month
    is_current = month == month_of(today)
    to_come = _still_to_come(session, month, today) if is_current else {}

    result = []
    for category_id, history in histories.items():
        current = _in_force(history, month)
        # A category can stop counting as spending after it was given a budget.
        if current is None or category_id not in names:
            continue
        spent = spending.get(category_id, {})
        so_far = spent.get(month, 0)
        result.append(
            BudgetStatus(
                category_id=category_id,
                name=names[category_id],
                limit_paise=current.limit_paise,
                rollover=current.rollover,
                carried_paise=_carried(history, spent, since, month) if current.rollover else 0,
                spent_paise=so_far,
                projected_paise=so_far + to_come.get(category_id, 0) if is_current else None,
            )
        )
    return sorted(result, key=lambda b: b.name)
