"""Spotting money that moved between the person's own accounts.

Paying a card bill shows up twice, once in the bank and once on the card. Counting it as spending
would count every purchase on the card twice.
"""

from __future__ import annotations

import itertools
import re
from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session, aliased

from kharcha.models import Account, Category, Transaction
from kharcha.services.ledger import recategorise
from kharcha.services.records import known_until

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
# With only one half on record there is no equal amount to back it up, so these ask for more.
_PAYS_CARD = re.compile(
    r"\bCREDIT ?CARD\b|\bCC (BILL|PAYMENT)\b|\bCARD BILL\b|\bCRED\b", re.IGNORECASE
)
_CARD_PAID = re.compile(
    r"^(?!.*\b(REFUND|REVERSAL)\b).*\b(PAYMENT|THANK YOU|AUTOPAY)\b", re.IGNORECASE
)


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
        taken = {name.lower() for name in session.scalars(select(Category.name))}
        names = itertools.chain(["Transfers"], (f"Transfers {n}" for n in itertools.count(2)))
        name = next(name for name in names if name.lower() not in taken)
        category = Category(name=name, kind="transfer")
        session.add(category)
        session.flush()
    return category


def match_transfers(session: Session) -> int:
    """Pair opposite amounts in different accounts that are close in time.

    The amounts must be equal to the paisa and the narrations must back it up.
    Rows the person categorised or split by hand are never changed. One they called a transfer can
    still be half of a pair, or the other half would count as income when it arrives.
    Returns the number of new pairs.
    """
    loose = session.scalars(
        select(Transaction)
        .outerjoin(Category, Transaction.category_id == Category.id)
        .where(
            Transaction.transfer_peer_id.is_(None),
            or_(
                Transaction.category_source.not_in(("manual", "split")),
                and_(Transaction.category_source == "manual", Category.kind == "transfer"),
            ),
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
            if item.category_source == "manual":
                continue
            item.category_id = category.id
            item.category_source = "transfer"
            item.confidence = None
        pairs += 1
    session.flush()
    return pairs


def waiting(session: Session, today: date) -> list[Transaction]:
    """Rows whose other half is most likely in a statement that has not been imported yet.

    The narration has to say that it is about paying a card, or the payee has to be one that has
    turned out to be another account before. And the records of that account have to end too early.
    """
    ends = known_until(session, today)
    if len(ends) < 2:
        return []
    kinds = {number: kind for number, kind in session.execute(select(Account.id, Account.kind))}
    peer = aliased(Transaction)
    before: defaultdict[tuple[int, str, bool], set[int]] = defaultdict(set)
    for account, merchant, paise, other in session.execute(
        select(
            Transaction.account_id, Transaction.merchant, Transaction.amount_paise, peer.account_id
        ).join(peer, Transaction.transfer_peer_id == peer.id)
    ):
        before[account, merchant, paise > 0].add(other)

    def likely(item: Transaction, received: bool) -> set[int]:
        found = set(before.get((item.account_id, item.merchant, received), ()))
        here, there, says_so = (
            ("card", "bank", _CARD_PAID) if received else ("bank", "card", _PAYS_CARD)
        )
        if kinds[item.account_id] == here and says_so.search(item.description):
            found |= {number for number, kind in kinds.items() if kind == there}
        return found - {item.account_id}

    loose = session.scalars(
        select(Transaction)
        .outerjoin(Category, Transaction.category_id == Category.id)
        .where(
            Transaction.transfer_peer_id.is_(None),
            Transaction.date.between(min(ends.values()) - LATEST, today),
            or_(
                Category.kind == "transfer",
                Transaction.category_source.in_(("none", "learned")),
            ),
        )
    )
    found = []
    for item in loose:
        received = item.amount_paise > 0
        # The last day on which the other half can still turn up.
        until = item.date + (-EARLIEST if received else LATEST)
        # Nobody imports a wallet, so there is no use in waiting for one.
        if any(
            ends.get(number, until) < until and kinds[number] != "cash"
            for number in likely(item, received)
        ):
            found.append(item)
    return found


def _mark_halves(session: Session, today: date) -> None:
    """Call it a transfer while only one half is on record. A card being paid is never income."""
    paid = session.scalars(
        select(Transaction)
        .join(Account, Transaction.account_id == Account.id)
        .where(Account.kind == "card", Transaction.amount_paise > 0)
    )
    for item in [*waiting(session, today), *(p for p in paid if _CARD_PAID.search(p.description))]:
        if item.transfer_peer_id is None and item.category_source in ("none", "learned"):
            item.category_id = transfer_category(session).id
            item.category_source, item.confidence = "transfer", None
    session.flush()


def release_orphans(session: Session) -> None:
    """Forget a transfer that has only one half, so that the row is looked at afresh."""
    orphans = session.scalars(
        select(Transaction).where(
            Transaction.category_source == "transfer", Transaction.transfer_peer_id.is_(None)
        )
    )
    for item in orphans:
        item.category_id, item.category_source = None, "none"
    session.flush()


def settle(session: Session, today: date | None = None) -> int:
    """Put categories and pairs in order after a change. Returns how many categories changed.

    Anything can leave half a pair behind or complete one, and half a pair counts as income.
    """
    categories = select(Transaction.id, Transaction.category_id)
    before = {number: category for number, category in session.execute(categories)}
    release_orphans(session)
    recategorise(session)
    match_transfers(session)
    _mark_halves(session, today or date.today())
    return sum(before[number] != category for number, category in session.execute(categories))
