"""Turning the bytes of a statement into rows we can trust."""

from __future__ import annotations

import csv
import io
import itertools
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date

from kharcha.money import AmountError, parse_amount
from kharcha.statements.dates import choose_format, parse_date
from kharcha.statements.layout import Layout, find_layout


class StatementError(ValueError):
    """The file as a whole cannot be read. The message is written for the person."""


@dataclass(frozen=True)
class ParsedRow:
    line: int
    date: date
    description: str
    amount_paise: int
    balance_paise: int | None


@dataclass(frozen=True)
class UnreadableRow:
    line: int
    reason: str
    text: str


@dataclass(frozen=True)
class BalanceCheck:
    """Whether each balance equals the one before it plus the transaction."""

    checked: int
    broken_lines: list[int]


@dataclass
class ParsedStatement:
    columns: dict[str, str]
    date_format: str
    date_is_guess: bool
    rows: list[ParsedRow] = field(default_factory=list)
    unreadable: list[UnreadableRow] = field(default_factory=list)
    balance_check: BalanceCheck | None = None


def _decode(data: bytes) -> str:
    if data.startswith((b"PK\x03\x04", b"\xd0\xcf\x11\xe0")):
        raise StatementError("This is an Excel file. Open it and save it as CSV, then import that.")
    if data.startswith(b"%PDF"):
        raise StatementError("This is a PDF. Download the statement as CSV instead.")
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        encodings = ["utf-16"]
    else:
        encodings = ["utf-8-sig", "cp1252"]
    for encoding in encodings:
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise StatementError("The file is not readable text. Save it as a UTF-8 CSV and try again.")


def _read_table(text: str) -> tuple[list[list[str]], Layout]:
    """Try each separator and keep the first that reveals a header row."""
    for delimiter in ",\t;|":
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
        try:
            rows = list(reader)
        except csv.Error:
            continue
        if layout := find_layout(rows):
            return rows, layout
    raise StatementError(
        "No transaction table found. The file needs a header row with a date, a description, "
        "and either an amount or separate debit and credit columns."
    )


def _is_decoration(row: list[str]) -> bool:
    """Blank lines and the ``*****`` rules some banks draw around the table."""
    return all(not cell.strip(" *-_=") for cell in row)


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

    parsed = parse_amount(layout.cell(row, "amount"))
    if parsed is None or parsed[0] == 0:
        raise AmountError("no amount")
    paise, side = parsed
    if side is None and (word := re.sub(r"[^a-z]", "", layout.cell(row, "side").lower())):
        if word in {"dr", "d", "debit", "withdrawal"}:
            side = "DR"
        elif word in {"cr", "c", "credit", "deposit"}:
            side = "CR"
    if side == "DR":
        return -abs(paise)
    if side == "CR":
        return abs(paise)
    return -paise if bare_is_spend else paise


def _check_balances(rows: list[ParsedRow]) -> BalanceCheck | None:
    pairs = [
        (before, after)
        for before, after in itertools.pairwise(rows)
        if before.balance_paise is not None and after.balance_paise is not None
    ]
    if not pairs:
        return None
    broken = [
        after.line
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
        fewer = len(backward_check.broken_lines) < len(forward_check.broken_lines)
        return backwards if fewer else rows
    return rows


def parse_statement(data: bytes, *, card: bool = False) -> ParsedStatement:
    """Read a CSV or tab-separated statement.

    Rows that cannot be read are returned with a reason and never dropped quietly. ``card`` says
    the file is a card statement, where an amount with no marker is a purchase.
    """
    table, layout = _read_table(_decode(data))
    body = [
        (number, row)
        for number, row in enumerate(table[layout.header_row + 1 :], start=layout.header_row + 2)
        if not _is_decoration(row)
    ]

    chosen = choose_format([d for _, row in body if (d := layout.cell(row, "date"))])
    if chosen is None:
        raise StatementError("The table was found, but no row in it has a date we can read.")
    date_format, is_guess = chosen

    markers = Counter(
        parsed[1]
        for _, row in body
        if "amount" in layout.columns and (parsed := _try_amount(layout.cell(row, "amount")))
    )
    has_negative = any(
        (parsed := _try_amount(layout.cell(row, "amount"))) and parsed[0] < 0 for _, row in body
    )
    # "500.00" next to "200.00 Cr" is a purchase. On a card so is any positive amount, unless
    # the file also has negative ones, in which case those are the purchases.
    bare_is_spend = (markers["CR"] > 0 and markers["DR"] == 0) or (card and not has_negative)

    header = table[layout.header_row]
    result = ParsedStatement(
        columns={name: header[index].strip() for name, index in layout.columns.items()},
        date_format=date_format,
        date_is_guess=is_guess,
    )
    for number, row in body:
        _read_row(result, number, row, layout, bare_is_spend)

    if not result.rows:
        raise StatementError("The table was found, but none of its rows could be read.")
    result.rows = _oldest_first(result.rows)
    result.balance_check = _check_balances(result.rows)
    return result


def _try_amount(text: str) -> tuple[int, str | None] | None:
    try:
        return parse_amount(text)
    except AmountError:
        return None


def _read_row(
    result: ParsedStatement, number: int, row: list[str], layout: Layout, bare_is_spend: bool
) -> None:
    description = " ".join(layout.cell(row, "description").split())
    date_text = layout.cell(row, "date")
    filled = [cell for cell in row if cell.strip()]

    if not date_text and len(filled) == 1 and description and result.rows:
        # A long narration wrapped on to its own line.
        last = result.rows[-1]
        joined = f"{last.description} {description}"[:500]
        result.rows[-1] = ParsedRow(
            last.line, last.date, joined, last.amount_paise, last.balance_paise
        )
        return

    def reject(reason: str) -> None:
        result.unreadable.append(UnreadableRow(number, reason, " | ".join(filled)[:300]))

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
        ParsedRow(number, parsed_date, description[:500] or "(blank)", amount, balance_paise)
    )
