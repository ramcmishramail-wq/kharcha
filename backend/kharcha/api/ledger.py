"""Accounts, categories, transactions and rules."""

from __future__ import annotations

import csv
import io
from collections.abc import Sequence
from datetime import date
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query, Response
from sqlalchemy import ColumnElement, case, func, or_, select
from sqlalchemy.orm import Session

from kharcha.api.deps import Db, Month, get_or_404, name_is_free
from kharcha.api.schemas import (
    AccountIn,
    AccountOut,
    BulkCategorise,
    CategoryIn,
    CategoryOut,
    Patched,
    RuleIn,
    RuleOut,
    RuleSaved,
    SplitIn,
    SplitOut,
    TransactionIn,
    TransactionOut,
    TransactionPage,
    TransactionPatch,
)
from kharcha.categorise import rule_matches
from kharcha.merchants import merchant_name
from kharcha.models import Account, Category, Rule, Split, Transaction
from kharcha.money import to_plain
from kharcha.months import first_day, last_day
from kharcha.services.ledger import (
    Invalid,
    base_key,
    fingerprint,
    recategorise,
    split_transaction,
)
from kharcha.services.reports import account_balances
from kharcha.services.transfers import release_orphans

router = APIRouter()


# Accounts


def _account_out(session: Session, account_id: int) -> dict[str, Any]:
    return next(row for row in account_balances(session) if row["id"] == account_id)


@router.get("/accounts", response_model=list[AccountOut])
def list_accounts(db: Db) -> Any:
    return account_balances(db)


@router.post("/accounts", response_model=AccountOut, status_code=201)
def add_account(body: AccountIn, db: Db) -> Any:
    name_is_free(db, Account, body.name)
    account = Account(**body.model_dump())
    db.add(account)
    db.flush()
    return _account_out(db, account.id)


@router.put("/accounts/{account_id}", response_model=AccountOut)
def edit_account(account_id: int, body: AccountIn, db: Db) -> Any:
    account = get_or_404(db, Account, account_id, "account")
    name_is_free(db, Account, body.name, account_id)
    account.name, account.kind = body.name, body.kind
    account.opening_paise = body.opening_paise
    db.flush()
    return _account_out(db, account_id)


@router.delete("/accounts/{account_id}", status_code=204)
def delete_account(account_id: int, db: Db) -> None:
    """Delete the account together with its transactions and imports."""
    db.delete(get_or_404(db, Account, account_id, "account"))
    db.flush()
    db.expire_all()
    release_orphans(db)
    recategorise(db)


# Categories


@router.get("/categories", response_model=list[CategoryOut])
def list_categories(db: Db) -> Any:
    return db.scalars(select(Category).order_by(Category.kind, Category.name)).all()


@router.post("/categories", response_model=CategoryOut, status_code=201)
def add_category(body: CategoryIn, db: Db) -> Any:
    name_is_free(db, Category, body.name)
    category = Category(**body.model_dump())
    db.add(category)
    db.flush()
    return category


@router.put("/categories/{category_id}", response_model=CategoryOut)
def edit_category(category_id: int, body: CategoryIn, db: Db) -> Any:
    category = get_or_404(db, Category, category_id, "category")
    name_is_free(db, Category, body.name, category_id)
    category.name, category.kind = body.name, body.kind
    db.flush()
    return category


@router.delete("/categories/{category_id}", status_code=204)
def delete_category(category_id: int, db: Db) -> None:
    """Delete the category with its rules and budgets. Its transactions become uncategorised."""
    category = get_or_404(db, Category, category_id, "category")
    in_split = select(Split.transaction_id).where(Split.category_id == category_id)
    affected = db.scalars(
        select(Transaction).where(
            or_(Transaction.category_id == category_id, Transaction.id.in_(in_split))
        )
    ).all()
    for item in affected:
        item.splits = []
        item.category_id, item.category_source, item.confidence = None, "none", None
        item.transfer_peer_id = None
    db.flush()
    db.delete(category)
    db.flush()
    db.expire_all()
    recategorise(db)


# Transactions


def _out(item: Transaction) -> TransactionOut:
    return TransactionOut(
        id=item.id,
        account_id=item.account_id,
        account=item.account.name,
        date=item.date,
        description=item.description,
        merchant=item.merchant,
        amount_paise=item.amount_paise,
        category_id=item.category_id,
        category=item.category.name if item.category else None,
        category_source=item.category_source,
        confidence=item.confidence,
        note=item.note,
        splits=[SplitOut.model_validate(part) for part in item.splits],
    )


def _filters(
    q: str | None,
    account_id: int | None,
    category: str | None,
    source: str | None,
    month: str | None,
    start: date | None,
    end: date | None,
) -> list[ColumnElement[bool]]:
    where: list[ColumnElement[bool]] = []
    if q and q.strip():
        text = q.strip()
        where.append(
            or_(
                *(
                    column.icontains(text, autoescape=True)
                    for column in (Transaction.description, Transaction.merchant, Transaction.note)
                )
            )
        )
    if account_id is not None:
        where.append(Transaction.account_id == account_id)
    if category == "none":
        where.append(Transaction.category_id.is_(None))
        where.append(Transaction.category_source != "split")
    elif category:
        if not category.isdecimal():
            raise Invalid("The category must be a number, or none.")
        in_split = select(Split.transaction_id).where(Split.category_id == int(category))
        where.append(or_(Transaction.category_id == int(category), Transaction.id.in_(in_split)))
    if source:
        where.append(Transaction.category_source == source)
    if month:
        where.append(Transaction.date.between(first_day(month), last_day(month)))
    if start:
        where.append(Transaction.date >= start)
    if end:
        where.append(Transaction.date <= end)
    return where


Source = Literal["none", "rule", "learned", "manual", "transfer", "split"]


@router.get("/transactions")
def list_transactions(
    db: Db,
    q: str | None = None,
    account_id: int | None = None,
    category: str | None = None,
    source: Source | None = None,
    month: Month | None = None,
    start: date | None = None,
    end: date | None = None,
    sort: Literal["newest", "oldest", "largest"] = "newest",
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> TransactionPage:
    where = _filters(q, account_id, category, source, month, start, end)
    order: dict[str, Sequence[ColumnElement[Any]]] = {
        "newest": (Transaction.date.desc(), Transaction.id.desc()),
        "oldest": (Transaction.date.asc(), Transaction.id.asc()),
        "largest": (func.abs(Transaction.amount_paise).desc(), Transaction.id.desc()),
    }
    amount = Transaction.amount_paise
    total, money_in, money_out = db.execute(
        select(
            func.count(),
            func.coalesce(func.sum(case((amount > 0, amount), else_=0)), 0),
            func.coalesce(func.sum(case((amount < 0, -amount), else_=0)), 0),
        )
        .select_from(Transaction)
        .where(*where)
    ).one()
    query = select(Transaction).where(*where).order_by(*order[sort]).limit(limit).offset(offset)
    return TransactionPage(
        items=[_out(item) for item in db.scalars(query)],
        total=total,
        money_in_paise=money_in,
        money_out_paise=money_out,
    )


def _safe_cell(text: str) -> str:
    """Stop a spreadsheet from running a narration that happens to look like a formula."""
    return f"'{text}" if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


@router.get("/transactions/export")
def export_transactions(
    db: Db,
    q: str | None = None,
    account_id: int | None = None,
    category: str | None = None,
    source: Source | None = None,
    month: Month | None = None,
    start: date | None = None,
    end: date | None = None,
) -> Response:
    where = _filters(q, account_id, category, source, month, start, end)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["Date", "Account", "Description", "Merchant", "Category", "Amount", "Note"])
    query = select(Transaction).where(*where).order_by(Transaction.date, Transaction.id)
    for item in db.scalars(query):
        name = item.category.name if item.category else ""
        # One row per part of a split, so that totals per category still come out right.
        parts = [(p.category.name, p.amount_paise) for p in item.splits]
        for category_name, paise in parts or [(name, item.amount_paise)]:
            writer.writerow(
                [
                    item.date.isoformat(),
                    _safe_cell(item.account.name),
                    _safe_cell(item.description),
                    _safe_cell(item.merchant),
                    _safe_cell(category_name),
                    to_plain(paise),
                    _safe_cell(item.note),
                ]
            )
    return Response(
        # The byte order mark is what makes Excel read the file as UTF-8.
        "\ufeff" + buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="transactions.csv"'},
    )


@router.post("/transactions", status_code=201)
def add_transaction(body: TransactionIn, db: Db) -> TransactionOut:
    get_or_404(db, Account, body.account_id, "account")
    if body.category_id is not None:
        get_or_404(db, Category, body.category_id, "category")
    if body.amount_paise == 0:
        raise Invalid("The amount is zero.")
    key = base_key(body.date, body.amount_paise, body.description)
    occurrence = 1
    while db.scalar(
        select(Transaction.id).where(
            Transaction.account_id == body.account_id,
            Transaction.fingerprint == fingerprint(key, occurrence),
        )
    ):
        occurrence += 1
    item = Transaction(
        **body.model_dump(),
        merchant=merchant_name(body.description),
        category_source="manual" if body.category_id is not None else "none",
        fingerprint=fingerprint(key, occurrence),
    )
    db.add(item)
    db.flush()
    if body.category_id is None:
        recategorise(db)
    db.refresh(item)
    return _out(item)


def _unpair(db: Session, item: Transaction) -> None:
    """The person says this is not a transfer, so the other half is not one either."""
    if item.transfer_peer_id is not None:
        peer = db.get(Transaction, item.transfer_peer_id)
        if peer is not None:
            peer.transfer_peer_id = None
        item.transfer_peer_id = None


def _set_category(db: Session, item: Transaction, category_id: int | None) -> None:
    _unpair(db, item)
    item.splits = []
    item.category_id = category_id
    # Clearing a category is a choice too. Without this the next import would fill it in again.
    item.category_source = "manual"
    item.confidence = None


@router.patch("/transactions/{transaction_id}")
def edit_transaction(transaction_id: int, body: TransactionPatch, db: Db) -> Patched:
    item = get_or_404(db, Transaction, transaction_id, "transaction")
    changed = 0
    if body.note is not None:
        item.note = body.note.strip()
    if "category_id" in body.model_fields_set:
        if body.category_id is not None:
            get_or_404(db, Category, body.category_id, "category")
        _set_category(db, item, body.category_id)
        db.flush()
        release_orphans(db)
        if body.remember and body.category_id is not None:
            _remember(db, item.merchant, body.category_id)
        changed = recategorise(db)
    db.flush()
    db.refresh(item)
    return Patched(transaction=_out(item), recategorised=changed)


def _remember(db: Session, merchant: str, category_id: int) -> None:
    """Put a rule for this merchant first, or repoint the one that is already there."""
    rule = db.scalar(
        select(Rule).where(Rule.match == "merchant", func.lower(Rule.pattern) == merchant.lower())
    )
    if rule is None:
        rule = Rule(match="merchant", pattern=merchant, direction="any", position=0)
        db.add(rule)
    rule.category_id = category_id
    first = db.scalar(select(func.min(Rule.position))) or 0
    rule.position = first - 1
    db.flush()


@router.put("/transactions/{transaction_id}/split")
def split(transaction_id: int, body: SplitIn, db: Db) -> TransactionOut:
    """Divide a transaction between categories. Setting a single category undoes it."""
    item = get_or_404(db, Transaction, transaction_id, "transaction")
    split_transaction(db, item, [(part.category_id, part.amount_paise) for part in body.parts])
    _unpair(db, item)
    db.flush()
    release_orphans(db)
    recategorise(db)
    db.refresh(item)
    return _out(item)


@router.post("/transactions/categorise")
def categorise_many(body: BulkCategorise, db: Db) -> dict[str, int]:
    if body.category_id is not None:
        get_or_404(db, Category, body.category_id, "category")
    items = db.scalars(select(Transaction).where(Transaction.id.in_(body.ids))).all()
    for item in items:
        _set_category(db, item, body.category_id)
    db.flush()
    release_orphans(db)
    return {"updated": len(items), "recategorised": recategorise(db)}


@router.delete("/transactions/{transaction_id}", status_code=204)
def delete_transaction(transaction_id: int, db: Db) -> None:
    db.delete(get_or_404(db, Transaction, transaction_id, "transaction"))
    db.flush()
    db.expire_all()
    release_orphans(db)
    recategorise(db)


# Rules


@router.get("/rules", response_model=list[RuleOut])
def list_rules(db: Db) -> Any:
    return db.scalars(select(Rule).order_by(Rule.position, Rule.id)).all()


def _check_rule(db: Session, body: RuleIn) -> None:
    get_or_404(db, Category, body.category_id, "category")


@router.post("/rules", status_code=201)
def add_rule(body: RuleIn, db: Db) -> RuleSaved:
    """New rules go first, because a new rule is usually an exception to an old one."""
    _check_rule(db, body)
    first = db.scalar(select(func.min(Rule.position))) or 0
    rule = Rule(**body.model_dump(), position=first - 1)
    db.add(rule)
    db.flush()
    return RuleSaved(recategorised=recategorise(db), rule=RuleOut.model_validate(rule))


@router.post("/rules/test")
def test_rule(body: RuleIn, db: Db) -> dict[str, Any]:
    """Which transactions a rule would match, without saving it."""
    _check_rule(db, body)
    rule = Rule(**body.model_dump(), position=0)
    hits = [
        item
        for item in db.scalars(select(Transaction).order_by(Transaction.date.desc()))
        if rule_matches(rule, item)
    ]
    return {"matches": len(hits), "examples": [_out(item) for item in hits[:5]]}


@router.put("/rules/order")
def order_rules(ids: list[int], db: Db) -> dict[str, int]:
    rules = {rule.id: rule for rule in db.scalars(select(Rule))}
    if sorted(ids) != sorted(rules):
        raise Invalid("The list of rules has changed. Reload and try again.")
    for position, rule_id in enumerate(ids, start=1):
        rules[rule_id].position = position
    db.flush()
    return {"recategorised": recategorise(db)}


@router.put("/rules/{rule_id}")
def edit_rule(rule_id: int, body: RuleIn, db: Db) -> RuleSaved:
    _check_rule(db, body)
    rule = get_or_404(db, Rule, rule_id, "rule")
    for name, value in body.model_dump().items():
        setattr(rule, name, value)
    db.flush()
    return RuleSaved(recategorised=recategorise(db), rule=RuleOut.model_validate(rule))


@router.delete("/rules/{rule_id}")
def delete_rule(rule_id: int, db: Db) -> dict[str, int]:
    db.delete(get_or_404(db, Rule, rule_id, "rule"))
    db.flush()
    return {"recategorised": recategorise(db)}
