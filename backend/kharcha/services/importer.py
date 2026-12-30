"""Previewing, committing and undoing statement imports."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from kharcha.categorise import Choice, Line
from kharcha.merchants import merchant_name, words_of
from kharcha.models import LAYOUT_LENGTH, Account, ImportBatch, Transaction
from kharcha.services.ledger import (
    Fingerprinter,
    Invalid,
    NotFound,
    build_categoriser,
)
from kharcha.services.transfers import settle
from kharcha.statements import DateOrder, ParsedRow, ParsedStatement, parse_table, read_table
from kharcha.statements.layout import signature


@dataclass(frozen=True)
class Reading:
    """How to open the file, and the person's corrections. None means the same as last time."""

    password: str | None = field(default=None, repr=False)
    order: DateOrder | None = None
    swap: bool | None = None


@dataclass(frozen=True)
class PreviewRow:
    row: ParsedRow
    merchant: str
    fingerprint: str
    duplicate: bool
    choice: Choice | None


@dataclass(frozen=True)
class Preview:
    account: Account
    statement: ParsedStatement
    date_is_guess: bool
    rows: list[PreviewRow]

    @property
    def new_rows(self) -> list[PreviewRow]:
        return [row for row in self.rows if not row.duplicate]


def _read(
    session: Session, account: Account, data: bytes, reading: Reading
) -> tuple[ParsedStatement, bool]:
    """Read the file the way the last one like it was read, unless told otherwise.

    The second value says whether the order of day and month is settled. A bank that writes the
    month first does so every time, so a correction made once should not have to be made again.
    """
    table = read_table(data, reading.password)
    last = session.scalar(
        select(ImportBatch)
        .where(
            ImportBatch.account_id == account.id,
            ImportBatch.layout == signature(table.header)[:LAYOUT_LENGTH],
        )
        .order_by(ImportBatch.id.desc())
        .limit(1)
    )
    order, swap = reading.order, reading.swap
    if last is not None:
        order = order or last.date_order
        swap = last.swapped if swap is None else swap
    statement = parse_table(table, card=account.kind == "card", order=order, swap=bool(swap))
    return statement, order is not None or not statement.either_order


def _likely_same(stored: Transaction, row: ParsedRow) -> int:
    """How well two lines with one date and amount agree on the rest. Zero means they do not.

    Many banks shorten the narration in one format and not in another. Equal balances settle it,
    and different ones rule it out. Without two balances to compare, the payee has to agree, or
    failing that some of the words.
    """
    if stored.balance_paise is not None and row.balance_paise is not None:
        return 2000 if stored.balance_paise == row.balance_paise else 0
    if stored.merchant == merchant_name(row.description):
        return 1000
    return len(words_of(stored.description) & words_of(row.description))


def _already_here(
    session: Session, account_id: int, rows: list[ParsedRow], marks: list[str]
) -> list[bool]:
    """Which rows of a file are stored already.

    The same content means the same transaction. What is left is compared with whatever is stored
    under the same date and amount, best matches first. Each stored row accounts for only one row
    of the file, so two purchases that look alike are still two.
    """
    stored = session.scalars(select(Transaction).where(Transaction.account_id == account_id)).all()
    prints = {item.fingerprint for item in stored}
    found = [mark in prints for mark in marks]
    in_file = set(marks)
    spare: defaultdict[tuple[date, int], list[Transaction]] = defaultdict(list)
    for item in stored:
        if item.fingerprint not in in_file:
            spare[item.date, item.amount_paise].append(item)
    pairs = [
        (score, index, item)
        for index, row in enumerate(rows)
        if not found[index]
        for item in spare.get((row.date, row.amount_paise), [])
        if (score := _likely_same(item, row))
    ]
    used: set[int] = set()
    for _, index, item in sorted(pairs, key=lambda pair: (-pair[0], pair[1], pair[2].id)):
        if not found[index] and item.id not in used:
            used.add(item.id)
            found[index] = True
    return found


def preview_import(
    session: Session, account_id: int, data: bytes, reading: Reading = Reading()
) -> Preview:
    """Read a statement and say what importing it would do. Changes nothing."""
    account = session.get(Account, account_id)
    if account is None:
        raise NotFound("account")
    statement, settled = _read(session, account, data, reading)
    prints = Fingerprinter()
    marks = [prints.next(r.date, r.amount_paise, r.description) for r in statement.rows]
    known = _already_here(session, account_id, statement.rows, marks)
    categoriser = build_categoriser(session)
    rows = []
    for row, mark, duplicate in zip(statement.rows, marks, known, strict=True):
        merchant = merchant_name(row.description)
        choice = categoriser.choose(Line(row.description, merchant, row.amount_paise))
        rows.append(PreviewRow(row, merchant, mark, duplicate, choice))
    return Preview(account, statement, not settled, rows)


def commit_import(
    session: Session, account_id: int, filename: str, data: bytes, reading: Reading = Reading()
) -> ImportBatch:
    preview = preview_import(session, account_id, data, reading)
    if not preview.new_rows:
        raise Invalid("Every transaction in this file has already been imported.")
    batch = ImportBatch(
        account_id=account_id,
        filename=filename[:255],
        added=len(preview.new_rows),
        duplicates=len(preview.rows) - len(preview.new_rows),
        unreadable=len(preview.statement.unreadable),
        layout=preview.statement.signature[:LAYOUT_LENGTH],
        date_order=preview.statement.date_order,
        swapped=preview.statement.swapped,
    )
    session.add(batch)
    session.flush()
    for item in preview.new_rows:
        session.add(
            Transaction(
                account_id=account_id,
                import_id=batch.id,
                date=item.row.date,
                description=item.row.description,
                merchant=item.merchant,
                amount_paise=item.row.amount_paise,
                balance_paise=item.row.balance_paise,
                category_id=item.choice.category_id if item.choice else None,
                category_source=item.choice.source if item.choice else "none",
                confidence=item.choice.confidence if item.choice else None,
                fingerprint=item.fingerprint,
            )
        )
    session.flush()
    # A second pass, because rows that rules just placed teach the learner about the others.
    settle(session)
    return batch


def undo_import(session: Session, import_id: int) -> int:
    """Delete an import and every transaction it added."""
    batch = session.get(ImportBatch, import_id)
    if batch is None:
        raise NotFound("import")
    removed = len(
        session.scalars(select(Transaction.id).where(Transaction.import_id == import_id)).all()
    )
    session.delete(batch)
    session.flush()
    session.expire_all()
    settle(session)
    return removed
