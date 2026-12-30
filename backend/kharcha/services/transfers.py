"""Spotting money that moved between the person's own accounts.

Paying a card bill shows up twice, once in the bank and once on the card. Counting it as spending
would count every purchase on the card twice.
"""

from __future__ import annotations

import re
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from kharcha.models import Category, Transaction

# A card can post a payment a day or two before the bank does, and slow transfers take longer.
EARLIEST, LATEST = timedelta(days=-2), timedelta(days=4)
# UPI and IMPS references have twelve digits, NEFT ones more. Phone numbers have ten.
_REFERENCE = re.compile(r"(?<!\d)\d{12,}(?!\d)")
_OWN = re.compile(r"\b(SELF|OWN)\b", re.IGNORECASE)
_MOVED = re.compile(r"\b(TRANSFER|TRF|TPT)\b", re.IGNORECASE)
_CARD = re.compile(
    r"\b(CREDIT CARD|CC|CARDS?|BILLDESK|CRED|AUTOPAY|PAYMENT RECEIVED|THANK YOU)\b", re.IGNORECASE
)
_CASH = re.compile(r"\b(ATM|ATW|NWD|CASH)\b", re.IGNORECASE)


def _same_reference(sent: Transaction, got: Transaction) -> bool:
    numbers = set(_REFERENCE.findall(sent.description))
    return bool(numbers & set(_REFERENCE.findall(got.description)))


def _looks_moved(sent: Transaction, got: Transaction) -> bool:
    """Equal amounts are not enough. What counts as evidence depends on the kinds of account.

    Someone paid 5,000 and received 5,000 in the same week far too often for "TRANSFER" in only
    one of the two narrations to settle it.
    """

    def either(pattern: re.Pattern[str]) -> bool:
        return bool(pattern.search(sent.description) or pattern.search(got.description))

    if _same_reference(sent, got) or either(_OWN):
        return True
    kinds = {sent.account.kind, got.account.kind}
    if "cash" in kinds:
        return either(_CASH)
    if got.account.kind == "card":
        return either(_CARD)
    return bool(_MOVED.search(sent.description) and _MOVED.search(got.description))


def transfer_category(session: Session) -> Category:
    category = session.scalar(
        select(Category).where(Category.kind == "transfer").order_by(Category.id)
    )
    if category is None:
        category = Category(name="Transfers", kind="transfer")
        session.add(category)
        session.flush()
    return category


def match_transfers(session: Session) -> int:
    """Pair opposite amounts in different accounts that are close in time.

    The amounts must be equal to the paisa and the narrations must back it up.
    Rows the person categorised or split by hand are never touched. Returns the number of new pairs.
    """
    loose = session.scalars(
        select(Transaction)
        .where(
            Transaction.transfer_peer_id.is_(None),
            Transaction.category_source.not_in(("manual", "split")),
        )
        .order_by(Transaction.date, Transaction.id)
    ).all()
    arrivals: dict[int, list[Transaction]] = {}
    for item in loose:
        if item.amount_paise > 0:
            arrivals.setdefault(item.amount_paise, []).append(item)

    pairs = 0
    category: Category | None = None
    for sent in loose:
        if sent.amount_paise >= 0:
            continue
        candidates = [
            got
            for got in arrivals.get(-sent.amount_paise, [])
            if got.account_id != sent.account_id
            and EARLIEST <= got.date - sent.date <= LATEST
            and _looks_moved(sent, got)
        ]
        if not candidates:
            continue
        got = min(
            candidates,
            key=lambda item: (
                not _same_reference(sent, item),
                abs(item.date - sent.date),
                item.id,
            ),
        )
        arrivals[got.amount_paise].remove(got)
        category = category or transfer_category(session)
        for item, peer in ((sent, got), (got, sent)):
            item.transfer_peer_id = peer.id
            item.category_id = category.id
            item.category_source = "transfer"
            item.confidence = None
        pairs += 1
    session.flush()
    return pairs


def release_orphans(session: Session) -> None:
    """Forget a match whose other half was deleted, so the row is categorised afresh."""
    orphans = session.scalars(
        select(Transaction).where(
            Transaction.category_source == "transfer", Transaction.transfer_peer_id.is_(None)
        )
    )
    for item in orphans:
        item.category_id, item.category_source = None, "none"
    session.flush()
