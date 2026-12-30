"""Net worth over time, savings goals and a look ahead at the balance."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from kharcha.models import Account, Goal, Holding, Transaction, Valuation
from kharcha.months import add_months, last_day, month_of, month_range, shift
from kharcha.services.ledger import Invalid, NotFound
from kharcha.services.records import SILENT, known_until, recorded_in_full
from kharcha.services.recurring import Recurring, find_recurring, next_due
from kharcha.services.reports import cashflow
from kharcha.services.transfers import waiting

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


def _payments_left(goal: Goal, due: date, today: date) -> int:
    """How many monthly payments fit in, counting one now unless this month has had one."""
    months = (due.year - today.year) * 12 + due.month - today.month
    if add_months(today, months) > due:
        months -= 1
    paid = any(e.amount_paise > 0 and month_of(e.date) == month_of(today) for e in goal.entries)
    return max(1, months if paid else months + 1)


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
        months_left = _payments_left(goal, goal.due, today)
        # Rounded up to a whole rupee, so the last month never falls short.
        monthly = -(-left // (months_left * 100)) * 100
    return GoalStatus(
        goal.id, goal.name, goal.target_paise, goal.due, saved, months_left, monthly, state
    )


def usual_left_over(session: Session, today: date, months: int = 3) -> int | None:
    """Average income less spending over the last months, leaving out any not fully on record.

    Salaries come early in the month, so half a month would look like a fortune left over.
    """
    end = shift(month_of(today), -1)
    full = recorded_in_full(session, end, months, today)
    used = [m for m in cashflow(session, end, months) if m.month in full]
    if not any(m.income_paise for m in used):
        # Someone who only imports a card has an income too. It is just not on record.
        return None
    return round(sum(m.net_paise for m in used) / len(used))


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
    # The first day that not every account has records for, if that is before today.
    guessed_from: date | None


def _due_dates(item: Recurring, today: date, end: date) -> list[date]:
    dates = []
    step = 1
    while (due := next_due(item.last_date, item.rhythm, step)) <= end:
        # A payment that is a few days late is still expected, so it is placed on tomorrow.
        dates.append(due if due > item.known_until else max(due, today + timedelta(days=1)))
        step += 1
    return dates


def forecast(session: Session, today: date, days: int) -> Forecast | None:
    """Carry the combined balance forward day by day.

    Regular payments land on their due dates. Everything else is spread evenly at the average of
    the last 90 days on record. Days that have passed but are not on record yet are filled in the
    same way. Card debt is included from the start, so paying the bill changes nothing.
    Returns ``None`` if there is less than four weeks of history to average, or it is too old, or
    it is only about cards.
    """
    first = session.scalar(select(func.min(Transaction.date)))
    ends = known_until(session, today)
    latest = max(ends.values(), default=None)
    # A card on its own has nothing to run out of. It is always below zero.
    holding = set(session.scalars(select(Account.id).where(Account.kind != "card")))
    if first is None or latest is None or not ends.keys() & holding:
        return None
    if (latest - first).days < MIN_HISTORY_DAYS or today - latest > SILENT:
        return None
    opening = session.scalar(select(func.coalesce(func.sum(Account.opening_paise), 0))) or 0
    moved = session.scalar(
        select(func.coalesce(func.sum(Transaction.amount_paise), 0)).where(
            Transaction.date <= today
        )
    )
    start = opening + (moved or 0)

    # Half of a transfer changes nothing for all accounts together, once the other half is counted.
    halves = waiting(session, today)
    start -= sum(item.amount_paise for item in halves)

    regular = [item for item in find_recurring(session, today) if item.active]
    keys = {(item.merchant, item.last_paise > 0) for item in regular}
    since = max(first, latest - timedelta(days=HISTORY_DAYS - 1))
    rows = session.execute(
        select(Transaction.account_id, Transaction.merchant, Transaction.amount_paise).where(
            Transaction.date.between(since, today),
            Transaction.transfer_peer_id.is_(None),
            Transaction.id.not_in([item.id for item in halves]),
        )
    )
    other: defaultdict[int, int] = defaultdict(int)
    for account, merchant, paise in rows:
        if (merchant, paise > 0) not in keys:
            other[account] += paise
    a_day = unseen = 0.0
    for account, known in ends.items():
        rate = other[account] / ((known - since).days + 1)
        a_day += rate
        unseen += rate * (today - known).days
    daily = round(a_day)
    start += round(unseen)

    end = today + timedelta(days=days)
    events = []
    for item in regular:
        amount = item.typical_paise if item.varies else item.last_paise
        for day in _due_dates(item, today, end):
            if day > today:
                events.append(ForecastEvent(day, item.merchant, amount))
            else:
                start += amount
    events.sort(key=lambda event: (event.date, event.merchant))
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
        guessed_from=known + timedelta(days=1) if (known := min(ends.values())) < today else None,
    )
