"""Previewing, committing and undoing statement imports."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from kharcha.categorise import Choice, Line
from kharcha.merchants import merchant_name
from kharcha.models import Account, ImportBatch, Transaction
from kharcha.services.ledger import (
    Fingerprinter,
    Invalid,
    NotFound,
    build_categoriser,
    recategorise,
)
from kharcha.services.transfers import match_transfers, release_orphans
from kharcha.statements import ParsedRow, ParsedStatement, parse_statement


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
    rows: list[PreviewRow]

    @property
    def new_rows(self) -> list[PreviewRow]:
        return [row for row in self.rows if not row.duplicate]


def preview_import(session: Session, account_id: int, data: bytes) -> Preview:
    """Read a statement and say what importing it would do. Changes nothing."""
    account = session.get(Account, account_id)
    if account is None:
        raise NotFound("account")
    statement = parse_statement(data, card=account.kind == "card")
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
    return Preview(account, statement, rows)


def commit_import(session: Session, account_id: int, filename: str, data: bytes) -> ImportBatch:
    preview = preview_import(session, account_id, data)
    if not preview.new_rows:
        raise Invalid("Every transaction in this file has already been imported.")
    batch = ImportBatch(
        account_id=account_id,
        filename=filename[:255],
        added=len(preview.new_rows),
        duplicates=len(preview.rows) - len(preview.new_rows),
        unreadable=len(preview.statement.unreadable),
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
