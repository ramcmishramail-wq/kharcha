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

WINDOW = timedelta(days=4)
_HINT = re.compile(
    r"\b(SELF|OWN|TRANSFER|TRF|CREDIT CARD|CC|CARD BILL|CARDS?|BILLDESK|CRED|AUTOPAY|"
    r"PAYMENT RECEIVED|PAYMENT THANK YOU|ATM|CASH)\b",
    re.IGNORECASE,
)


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

    The amounts must be equal to the paisa and at least one narration must hint at a transfer.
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
            and abs(got.date - sent.date) <= WINDOW
            and (_HINT.search(sent.description) or _HINT.search(got.description))
        ]
        if not candidates:
            continue
        got = min(candidates, key=lambda item: (abs(item.date - sent.date), item.id))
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
