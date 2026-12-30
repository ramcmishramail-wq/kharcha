"""How far the records reach.

Statements arrive days or weeks after the spending they list, and each account's on a day of its
own. What came after the last one is not on record yet, which is not the same as nothing.
"""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from kharcha.models import Transaction
from kharcha.months import first_day, last_day, month_of, month_range, shift

# A few days without a transaction are ordinary, and nothing to read anything into.
QUIET = timedelta(days=3)
# An account this far behind the others is out of use, so there silence does mean that it is over.
SILENT = timedelta(days=45)


def _covered(day: date, today: date) -> date:
    """The day up to which a statement that lists ``day`` last most likely ran.

    That is today or the end of the month, if either came within a few days. Otherwise a month
    would count as unfinished whenever nothing was bought on the 31st.
    """
    for end in (today, last_day(month_of(day))):
        if day <= end <= min(today, day + QUIET):
            return end
    return day


def known_until(session: Session, today: date) -> dict[int, date]:
    """The last day on record for each account that has any records."""
    rows = session.execute(
        select(Transaction.account_id, func.max(Transaction.date))
        .where(Transaction.date <= today)
        .group_by(Transaction.account_id)
    )
    last = {account: _covered(day, today) for account, day in rows}
    latest = max(last.values(), default=today)
    return {
        account: day if QUIET < latest - day <= SILENT else latest for account, day in last.items()
    }


def known_from(session: Session) -> date | None:
    """The first day on record, or the first of that month if that is only a few days before."""
    first: date | None = session.scalar(select(func.min(Transaction.date)))
    if first is not None and first - first.replace(day=1) <= QUIET:
        return first.replace(day=1)
    return first


def recorded_in_full(session: Session, end_month: str, count: int, today: date) -> list[str]:
    """Which of the ``count`` months up to ``end_month`` are on record from start to end.

    Half a month has half the spending, so counting it would make an average look low.
    """
    window = list(month_range(shift(end_month, 1 - count), end_month))
    since = known_from(session)
    until = min(known_until(session, today).values(), default=None)
    if since is None or until is None:
        return []
    any_records = set(
        session.scalars(
            select(func.strftime("%Y-%m", Transaction.date))
            .where(Transaction.date.between(first_day(window[0]), last_day(end_month)))
            .distinct()
        )
    )
    return [
        month
        for month in window
        if month in any_records and since <= first_day(month) and last_day(month) <= until
    ]
