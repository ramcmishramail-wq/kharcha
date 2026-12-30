"""Previewing, committing and undoing statement imports."""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from kharcha.categorise import Choice, Line
from kharcha.merchants import merchant_name
from kharcha.models import LAYOUT_LENGTH, Account, ImportBatch, Transaction
from kharcha.services.ledger import (
    Fingerprinter,
    Invalid,
    NotFound,
    build_categoriser,
    recategorise,
)
from kharcha.services.transfers import match_transfers, release_orphans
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


def preview_import(
    session: Session, account_id: int, data: bytes, reading: Reading = Reading()
) -> Preview:
    """Read a statement and say what importing it would do. Changes nothing."""
    account = session.get(Account, account_id)
    if account is None:
        raise NotFound("account")
    statement, settled = _read(session, account, data, reading)
    known = set(
        session.scalars(select(Transaction.fingerprint).where(Transaction.account_id == account_id))
    )
    categoriser = build_categoriser(session)
    prints = Fingerprinter()
    rows = []
    for row in statement.rows:
        merchant = merchant_name(row.description)
        mark = prints.next(row.date, row.amount_paise, row.description)
        choice = categoriser.choose(Line(row.description, merchant, row.amount_paise))
        rows.append(PreviewRow(row, merchant, mark, mark in known, choice))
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
    recategorise(session)
    match_transfers(session)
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
    release_orphans(session)
    recategorise(session)
    return removed
