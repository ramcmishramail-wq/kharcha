"""Checking an account against the balances its bank printed.

The preview of a file can only check that one file. This looks across everything recorded for an
account, which is how a statement nobody imported gives itself away: the bank's balance jumps
between two others. It also finds the opposite, something typed by hand that a later statement
brought in a second time.
"""

from __future__ import annotations

import itertools
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from kharcha.models import Account, Transaction


@dataclass(frozen=True)
class Row:
    date: date
    amount: int
    balance: int | None


@dataclass(frozen=True)
class Gap:
    """A stretch between two printed balances that the transactions here do not explain.

    ``missing`` is money the bank moved that is not recorded here. ``extra`` is money recorded
    here although the bank's balance did not move.
    """

    kind: Literal["missing", "extra"]
    after: date
    before: date
    amount_paise: int


@dataclass(frozen=True)
class Check:
    """How the account stood when the bank last printed a balance.

    ``opening_paise`` is what the opening balance has to be for the first statement to fit.
    """

    as_of: date
    stated_paise: int
    ledger_paise: int
    opening_paise: int
    gaps: list[Gap] = field(default_factory=list)


def _runs(rows: list[Row], expected: int) -> list[tuple[int, int]]:
    """Join one day's rows end to end, and give the first and last balance of each run.

    One run means the day is complete. The order in which the rows are stored is no guide, because
    a day may be spread over two files that were imported in either order. Each row leads from one
    balance to another, so this is a matter of finding paths through them.
    """
    onward: dict[int, list[int]] = {}
    spare: Counter[int] = Counter()
    for row in rows:
        assert row.balance is not None
        before = row.balance - row.amount
        onward.setdefault(before, []).append(row.balance)
        spare[before] += 1
        spare[row.balance] -= 1

    seen: set[int] = set()

    def walk(balance: int) -> int:
        seen.add(balance)
        while onward.get(balance):
            balance = onward[balance].pop(0)
            seen.add(balance)
        return balance

    # A run has to begin wherever more rows lead away from a balance than up to it.
    heads = [balance for balance in onward for _ in range(spare[balance])]
    runs = [(head, walk(head)) for head in heads]
    # What is left goes round in circles, such as a payment and its refund. A circle that touches a
    # run is part of it. One that touches nothing stands alone.
    while left := [balance for balance in onward if onward[balance]]:
        touching = next((balance for balance in left if balance in seen), None)
        if touching is not None:
            walk(touching)
        else:
            start = expected if expected in left else left[0]
            runs.append((start, walk(start)))
    return sorted(runs, key=lambda run: run[0] != expected)


def check_rows(opening: int, rows: Iterable[Row]) -> Check | None:
    """Follow the printed balances through ``rows``, which must be sorted by date."""
    total = opening
    # Recorded since the last printed balance, with no balance of its own to confirm it.
    entered = 0
    check: Check | None = None
    gaps: list[Gap] = []
    for day, group in itertools.groupby(rows, key=lambda row: row.date):
        today = list(group)
        printed = [row for row in today if row.balance is not None]
        loose = sum(row.amount for row in today if row.balance is None)
        total += sum(row.amount for row in today)
        if not printed:
            entered += loose
            continue

        runs = _runs(printed, (opening if check is None else check.stated_paise) + entered)
        first = runs[0][0]
        if check is None:
            needed = first - entered
        else:
            needed = check.opening_paise
            moved = first - check.stated_paise
            if moved == entered + loose:
                entered, loose = moved, 0
            if moved != entered:
                kind: Literal["missing", "extra"] = "missing" if moved else "extra"
                gaps.append(Gap(kind, check.as_of, day, moved - entered if moved else entered))
        for (_, end), (begin, _) in itertools.pairwise(runs):
            if begin - end == loose:
                loose = 0
            else:
                gaps.append(Gap("missing", day, day, begin - end))
        entered = loose
        check = Check(day, runs[-1][1], total - loose, needed, gaps)
    return check


def check_accounts(session: Session) -> dict[int, Check]:
    """A check for each bank account whose statements print a balance.

    Cards are left out. They print what is owed, what is left of the limit, or nothing at all.
    """
    openings = {
        account.id: account.opening_paise
        for account in session.scalars(select(Account).where(Account.kind == "bank"))
    }
    found = session.execute(
        select(
            Transaction.account_id,
            Transaction.date,
            Transaction.amount_paise,
            Transaction.balance_paise,
        )
        .where(Transaction.account_id.in_(openings))
        .order_by(Transaction.account_id, Transaction.date, Transaction.id)
    )
    checks = {}
    for account_id, group in itertools.groupby(found, key=lambda row: row[0]):
        rows = (Row(day, amount, balance) for _, day, amount, balance in group)
        if check := check_rows(openings[account_id], rows):
            checks[account_id] = check
    return checks
