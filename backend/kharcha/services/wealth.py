"""Net worth over time, savings goals and a look ahead at the balance."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from kharcha.models import Account, Goal, Holding, Transaction, Valuation
from kharcha.months import last_day, month_of, month_range, shift
from kharcha.services.ledger import Invalid, NotFound
from kharcha.services.recurring import Recurring, find_recurring, next_due
from kharcha.services.reports import cashflow

HISTORY_DAYS = 90
MIN_HISTORY_DAYS = 28


@dataclass(frozen=True)
class NetWorth:
    """Accounts in credit and assets are ``owned``. Card balances and loans are ``owed``."""

    month: str
    owned_paise: int
    owed_paise: int

    @property
    def net_paise(self) -> int:
        return self.owned_paise - self.owed_paise


def value_on(holding: Holding, day: date) -> int:
    known = [v.value_paise for v in holding.values if v.date <= day]
    return known[-1] if known else 0


def net_worth(session: Session, end_month: str, months: int, today: date) -> list[NetWorth]:
    """Net worth at the end of each month, or today for the month in progress.

    An account counts from its first transaction. Before that its opening balance would claim to
    know something about months nobody has imported.
    """
    accounts = {a.id: a.opening_paise for a in session.scalars(select(Account))}
    holdings = session.scalars(select(Holding)).all()
    changes: dict[tuple[int, str], int] = {}
    first_seen: dict[int, str] = {}
    month = func.strftime("%Y-%m", Transaction.date)
    rows = session.execute(
        select(Transaction.account_id, month, func.sum(Transaction.amount_paise))
        .where(Transaction.date <= today)
        .group_by(Transaction.account_id, month)
        .order_by(month)
    )
    for account_id, name, amount in rows:
        changes[account_id, name] = amount
        first_seen.setdefault(account_id, name)

    start = shift(end_month, 1 - months)
    earliest = min([start, *first_seen.values()])
    balances = dict(accounts)
    result = []
    for name in month_range(earliest, end_month):
        for account_id in balances:
            balances[account_id] += changes.get((account_id, name), 0)
        if name < start:
            continue
        day = min(last_day(name), today)
        parts = [
            balance
            for account_id, balance in balances.items()
            if first_seen.get(account_id, month_of(today)) <= name
        ]
        parts += [value_on(h, day) * (1 if h.kind == "asset" else -1) for h in holdings]
        result.append(
            NetWorth(name, sum(p for p in parts if p > 0), -sum(p for p in parts if p < 0))
        )
    return result


def record_value(session: Session, holding_id: int, day: date, value_paise: int) -> None:
    """Note what a holding is worth. A second value for the same day replaces the first."""
    if session.get(Holding, holding_id) is None:
        raise NotFound("holding")
    row = session.scalar(
        select(Valuation).where(Valuation.holding_id == holding_id, Valuation.date == day)
    )
    if row is None:
        session.add(Valuation(holding_id=holding_id, date=day, value_paise=value_paise))
    else:
        row.value_paise = value_paise
    session.flush()


@dataclass(frozen=True)
class GoalStatus:
    id: int
    name: str
    target_paise: int
    due: date | None
    saved_paise: int
    months_left: int | None
    monthly_paise: int | None
    state: str


def _months_until(today: date, due: date) -> int:
    """How many more months can add to the goal. In the month it falls due, that is one."""
    return max(1, (due.year - today.year) * 12 + due.month - today.month)


def goal_status(goal: Goal, today: date) -> GoalStatus:
    saved = sum(entry.amount_paise for entry in goal.entries)
    left = goal.target_paise - saved
    months_left = monthly = None
    if left <= 0:
        state = "reached"
    elif goal.due is None:
        state = "open"
    elif goal.due < today:
        state = "late"
    else:
        state = "saving"
        months_left = _months_until(today, goal.due)
        # Rounded up to a whole rupee, so the last month never falls short.
        monthly = -(-left // (months_left * 100)) * 100
    return GoalStatus(
        goal.id, goal.name, goal.target_paise, goal.due, saved, months_left, monthly, state
    )


def usual_left_over(session: Session, today: date, months: int = 3) -> int | None:
    """Average income less spending over the last full months that have any records."""
    flows = cashflow(session, shift(month_of(today), -1), months)
    used = [m.net_paise for m in flows if m.income_paise or m.spending_paise]
    return round(sum(used) / len(used)) if used else None


def check_goal_entry(goal: Goal, amount_paise: int) -> None:
    if amount_paise == 0:
        raise Invalid("The amount is zero.")
    if sum(entry.amount_paise for entry in goal.entries) + amount_paise < 0:
        raise Invalid("That is more than the goal has saved.")


@dataclass(frozen=True)
class ForecastEvent:
    date: date
    merchant: str
    amount_paise: int


@dataclass(frozen=True)
class Forecast:
    start_paise: int
    daily_paise: int
    balances: list[int]
    events: list[ForecastEvent]
    lowest_paise: int
    lowest_date: date


def _due_dates(item: Recurring, today: date, end: date) -> list[date]:
    dates = []
    step = 1
    while (due := next_due(item.last_date, item.rhythm, step)) <= end:
        # A payment that is a few days late is still expected, so it is placed on tomorrow.
        dates.append(max(due, today + timedelta(days=1)))
        step += 1
    return dates


def forecast(session: Session, today: date, days: int) -> Forecast | None:
    """Carry the combined balance forward day by day.

    Regular payments land on their due dates. Everything else is spread evenly at the average of
    the last 90 days. Card debt is included from the start, so paying the bill changes nothing.
    Returns ``None`` when there is less than four weeks of history to average.
    """
    first = session.scalar(select(func.min(Transaction.date)))
    if first is None or (today - first).days < MIN_HISTORY_DAYS:
        return None
    opening = session.scalar(select(func.coalesce(func.sum(Account.opening_paise), 0))) or 0
    moved = session.scalar(
        select(func.coalesce(func.sum(Transaction.amount_paise), 0)).where(
            Transaction.date <= today
        )
    )
    start = opening + (moved or 0)

    regular = [item for item in find_recurring(session, today) if item.active]
    keys = {(item.merchant, item.last_paise > 0) for item in regular}
    since = max(first, today - timedelta(days=HISTORY_DAYS - 1))
    span = (today - since).days + 1
    rows = session.execute(
        select(Transaction.merchant, Transaction.amount_paise).where(
            Transaction.date.between(since, today), Transaction.transfer_peer_id.is_(None)
        )
    )
    other = sum(paise for merchant, paise in rows if (merchant, paise > 0) not in keys)
    daily = round(other / span)

    end = today + timedelta(days=days)
    events = sorted(
        (
            ForecastEvent(
                day, item.merchant, item.typical_paise if item.varies else item.last_paise
            )
            for item in regular
            for day in _due_dates(item, today, end)
        ),
        key=lambda event: (event.date, event.merchant),
    )
    balance = start
    balances = [start]
    for number in range(1, days + 1):
        day = today + timedelta(days=number)
        balance += daily + sum(event.amount_paise for event in events if event.date == day)
        balances.append(balance)
    lowest = min(balances)
    return Forecast(
        start_paise=start,
        daily_paise=daily,
        balances=balances,
        events=events,
        lowest_paise=lowest,
        lowest_date=today + timedelta(days=balances.index(lowest)),
    )
