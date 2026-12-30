"""Turning the bytes of a statement into rows we can trust."""

from __future__ import annotations

import itertools
import re
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import date

from kharcha.money import AmountError, parse_amount
from kharcha.statements.dates import DateOrder, choose_format, order_of, parse_date
from kharcha.statements.layout import Layout, signature
from kharcha.statements.tables import StatementError, Table, read_table

_DEBIT_WORDS = {"dr", "d", "debit", "withdrawal"}
_CREDIT_WORDS = {"cr", "c", "credit", "deposit"}


@dataclass(frozen=True)
class ParsedRow:
    place: str
    date: date
    description: str
    amount_paise: int
    balance_paise: int | None


@dataclass(frozen=True)
class UnreadableRow:
    place: str
    reason: str
    text: str


@dataclass(frozen=True)
class BalanceCheck:
    """Whether each balance equals the one before it plus the transaction."""

    checked: int
    broken_places: list[str]


@dataclass
class ParsedStatement:
    """``date_order`` is how the dates were read, and ``either_order`` says both ways fit them."""

    signature: str
    columns: dict[str, str]
    date_format: str
    date_order: DateOrder | None
    either_order: bool
    swapped: bool = False
    rows: list[ParsedRow] = field(default_factory=list)
    unreadable: list[UnreadableRow] = field(default_factory=list)
    balance_check: BalanceCheck | None = None


def parse_statement(
    data: bytes,
    *,
    card: bool = False,
    password: str | None = None,
    order: DateOrder | None = None,
    swap: bool = False,
) -> ParsedStatement:
    """Read a statement in any supported format. See ``parse_table`` for the options."""
    return parse_table(read_table(data, password), card=card, order=order, swap=swap)


def parse_table(
    table: Table, *, card: bool = False, order: DateOrder | None = None, swap: bool = False
) -> ParsedStatement:
    """Make sense of the rows of a statement.

    Rows that cannot be read are returned with a reason and never dropped quietly. ``card`` says
    the file is a card statement. ``order`` settles dates that can be read two ways, and ``swap``
    exchanges money in and money out, for a file that has them the other way round.
    """
    layout, header = table.layout, table.header
    start = layout.header_row + 1
    body = [
        (place, row)
        for place, row in zip(table.places[start:], table.rows[start:], strict=True)
        # Long statements repeat the header on every page.
        if not _is_decoration(row) and row != header
    ]

    chosen = choose_format([d for _, row in body if (d := layout.cell(row, "date"))], order)
    if chosen is None:
        raise StatementError("The table was found, but no row in it has a date we can read.")
    date_format, either_order = chosen

    separate = {"debit", "credit"} <= layout.columns.keys()
    amounts = [] if separate else [a for _, row in body if (a := _try_amount(row, layout))]
    bare_is_spend = _bare_is_spend(amounts, card)

    result = ParsedStatement(
        signature=signature(header),
        columns={name: header[index].strip() for name, index in layout.columns.items()},
        date_format=date_format,
        date_order=order_of(date_format),
        either_order=either_order,
        swapped=swap,
    )
    for place, row in body:
        _read_row(result, place, row, layout, bare_is_spend)

    if not result.rows:
        raise StatementError("The table was found, but none of its rows could be read.")
    result.rows = _oldest_first(result.rows)
    _use_balances(result, direction_known=separate or card or any(side for _, side in amounts))
    if swap:
        result.rows = _turned(result.rows)
        result.balance_check = _check_balances(result.rows)
    return result


def _is_decoration(row: list[str]) -> bool:
    """Blank lines and the ``*****`` rules some banks draw around the table."""
    return all(not cell.strip(" *-_=") for cell in row)


# Amounts


def _marked_amount(row: list[str], layout: Layout) -> tuple[int, str | None] | None:
    """The amount with its Dr or Cr marker, which some banks give a column of its own."""
    parsed = parse_amount(layout.cell(row, "amount"))
    if parsed is None or parsed[1] is not None:
        return parsed
    word = re.sub(r"[^a-z]", "", layout.cell(row, "side").lower())
    return parsed[0], "DR" if word in _DEBIT_WORDS else "CR" if word in _CREDIT_WORDS else None


def _try_amount(row: list[str], layout: Layout) -> tuple[int, str | None] | None:
    try:
        return _marked_amount(row, layout)
    except AmountError:
        return None


def _bare_is_spend(amounts: list[tuple[int, str | None]], card: bool) -> bool:
    """Whether a positive amount with no marker is money going out."""
    sides = Counter(side for _, side in amounts)
    if bool(sides["CR"]) != bool(sides["DR"]):
        # "500.00" next to "200.00 Cr" is a purchase, because only the unusual side is marked.
        return sides["CR"] > 0
    # Most lines on a card are purchases, so the sign that most amounts have means spending.
    bare = [paise for paise, side in amounts if side is None]
    return card and sum(paise > 0 for paise in bare) > sum(paise < 0 for paise in bare)


def _signed_amount(row: list[str], layout: Layout, bare_is_spend: bool) -> int:
    if "debit" in layout.columns and "credit" in layout.columns:
        debit = parse_amount(layout.cell(row, "debit"))
        credit = parse_amount(layout.cell(row, "credit"))
        # A reversal can be printed as a negative debit, so the sign is kept.
        out_paise = debit[0] if debit else 0
        in_paise = credit[0] if credit else 0
        if out_paise and in_paise:
            raise AmountError("both a debit and a credit are filled in")
        if not out_paise and not in_paise:
            raise AmountError("no amount")
        return in_paise - out_paise

    parsed = _marked_amount(row, layout)
    if parsed is None or parsed[0] == 0:
        raise AmountError("no amount")
    paise, side = parsed
    if side is not None:
        return -abs(paise) if side == "DR" else abs(paise)
    return -paise if bare_is_spend else paise


def _turned(rows: list[ParsedRow]) -> list[ParsedRow]:
    return [replace(row, amount_paise=-row.amount_paise) for row in rows]


# Balances


def _check_balances(rows: list[ParsedRow]) -> BalanceCheck | None:
    pairs = [
        (before, after)
        for before, after in itertools.pairwise(rows)
        if before.balance_paise is not None and after.balance_paise is not None
    ]
    if not pairs:
        return None
    broken = [
        after.place
        for before, after in pairs
        if (before.balance_paise or 0) + after.amount_paise != after.balance_paise
    ]
    return BalanceCheck(len(pairs), broken)


def _oldest_first(rows: list[ParsedRow]) -> list[ParsedRow]:
    """Statements run in either direction. Within one day only the balances can tell which."""
    if len(rows) < 2:
        return rows
    backwards = rows[::-1]
    if rows[0].date != rows[-1].date:
        return rows if rows[0].date < rows[-1].date else backwards
    forward_check, backward_check = _check_balances(rows), _check_balances(backwards)
    if forward_check and backward_check:
        fewer = len(backward_check.broken_places) < len(forward_check.broken_places)
        return backwards if fewer else rows
    return rows


def _use_balances(result: ParsedStatement, *, direction_known: bool) -> None:
    """Check the balances, which may also reveal that one of two columns reads backwards.

    When the balances only add up with every amount turned round, either the amounts are the wrong
    way round or the balance is what is owed, going up with each purchase. If the file, or its
    being a card, says which way the money went, it is the balance that needs turning.
    """
    result.balance_check = _check_balances(result.rows)
    turned = _check_balances(_turned(result.rows))
    if not result.balance_check or not turned:
        return
    if len(turned.broken_places) >= len(result.balance_check.broken_places):
        return
    result.balance_check = turned
    if direction_known:
        result.rows = [
            replace(row, balance_paise=None if row.balance_paise is None else -row.balance_paise)
            for row in result.rows
        ]
    else:
        result.rows = _turned(result.rows)


# Rows


def _read_row(
    result: ParsedStatement, place: str, row: list[str], layout: Layout, bare_is_spend: bool
) -> None:
    description = " ".join(layout.cell(row, "description").split())
    date_text = layout.cell(row, "date")
    filled = [cell for cell in row if cell.strip()]

    if not date_text and len(filled) == 1 and description and result.rows:
        # A long narration wrapped on to its own line.
        last = result.rows[-1]
        result.rows[-1] = replace(last, description=f"{last.description} {description}"[:500])
        return

    def reject(reason: str) -> None:
        result.unreadable.append(UnreadableRow(place, reason, " | ".join(filled)[:300]))

    parsed_date = parse_date(date_text, result.date_format) if date_text else None
    if parsed_date is None:
        reject("no date" if not date_text else f"date does not match the rest: {date_text!r}")
        return
    try:
        amount = _signed_amount(row, layout, bare_is_spend)
        balance = parse_amount(layout.cell(row, "balance"))
    except AmountError as exc:
        reject(str(exc))
        return

    balance_paise = None
    if balance:
        balance_paise = -abs(balance[0]) if balance[1] == "DR" else balance[0]
    result.rows.append(
        ParsedRow(place, parsed_date, description[:500] or "(blank)", amount, balance_paise)
    )
