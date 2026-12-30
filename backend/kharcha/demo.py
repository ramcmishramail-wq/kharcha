"""Invented statements for trying the app. No real person's data is in here.

The generator writes statement files and the ordinary importer reads them, so the demo exercises
the same path as a real download.
"""

from __future__ import annotations

import csv
import io
import random
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from kharcha.models import Account, Category, Goal, GoalEntry, Holding, Rule, Transaction, Valuation
from kharcha.months import first_day, last_day, month_of, month_range, shift
from kharcha.services.budgets import set_budget
from kharcha.services.importer import commit_import
from kharcha.services.ledger import Invalid, split_transaction

BANK, CARD = "Savings account", "Credit card"
OPENING = 85_000_00


@dataclass(frozen=True)
class Entry:
    day: date
    text: str
    paise: int


class Generator:
    def __init__(self, end: date, months: int = 14, seed: int = 7) -> None:
        self.random = random.Random(seed)
        self.end = end
        self.months = list(month_range(shift(month_of(end), 1 - months), month_of(end)))
        self.bank: list[Entry] = []
        self.card: list[Entry] = []
        due = 0
        for index, month in enumerate(self.months):
            due = self._month(index, month, due)
        self.bank = sorted((e for e in self.bank if e.day <= end), key=lambda e: e.day)
        self.card = sorted((e for e in self.card if e.day <= end), key=lambda e: e.day)

    def _ref(self) -> str:
        return str(self.random.randint(10**11, 10**12 - 1))

    def _upi(self, name: str) -> str:
        handle = name.replace(" ", "").lower()
        return f"UPI-{name}-{handle}@okbank-UTIB0000{self.random.randint(100, 999)}-{self._ref()}"

    def _around(self, rupees: float, spread: float = 0.35) -> int:
        """A price near the given one. Most shops charge whole rupees."""
        value = max(rupees * self.random.uniform(1 - spread, 1 + spread), 10)
        return round(value) * 100

    def _days(self, month: str, times: int) -> Iterator[date]:
        start, length = first_day(month), last_day(month).day
        for _ in range(times):
            yield start + timedelta(days=self.random.randrange(length))

    def _month(self, index: int, month: str, card_due: int) -> int:
        rand, start = self.random, first_day(month)

        def on(day: int) -> date:
            return start.replace(day=min(day, last_day(month).day))

        def bank(day: date, text: str, paise: int) -> None:
            self.bank.append(Entry(day, text, paise))

        def card(day: date, text: str, paise: int) -> None:
            self.card.append(Entry(day, text, paise))

        salary = 92_000_00 if index < 8 else 1_01_000_00
        bank(on(1), f"NEFT CR-CITI0000004-NIMBUS SOFTWARE PVT LTD-SALARY {start:%b %Y}".upper(),
             salary)  # fmt: skip
        bank(on(2), f"IMPS-{self._ref()}-MEERA KULKARNI-HOUSE RENT", -24_000_00)
        bank(on(5), "ACH D- GROWW MUTUAL FUND SIP-" + self._ref(), -10_000_00)
        bank(on(7), f"BILLPAY-BESCOM ELECTRICITY-{self._ref()}",
             -self._around(1900 if start.month in (3, 4, 5, 6) else 1150, 0.2))  # fmt: skip
        bank(on(9), f"UPI-ACT FIBERNET-actcorp@okbank-{self._ref()}", -943_00)
        if card_due:
            bank(on(18), f"IB BILLPAY DR-CREDIT CARD-XX4417 {self._ref()}", -card_due)
            card(on(19), "PAYMENT RECEIVED THANK YOU", card_due)
        if start.month % 3 == 0:
            bank(on(30), "INTEREST PAID TILL " + f"{last_day(month):%d-%b-%Y}".upper(),
                 self._around(640, 0.2))  # fmt: skip

        for day in self._days(month, rand.randint(5, 8)):
            bank(day, self._upi(rand.choice(["BLINKIT", "ZEPTO", "SRI LAKSHMI STORES"])),
                 -self._around(520, 0.6))  # fmt: skip
        for day in self._days(month, rand.randint(4, 7)):
            bank(day, self._upi(rand.choice(["RAPIDO", "NAMMA METRO", "UBER INDIA"])),
                 -self._around(170, 0.6))  # fmt: skip
        for day in self._days(month, rand.randint(3, 6)):
            cafe = rand.choice(
                ["THIRD WAVE COFFEE", "VIDYARTHI BHAVAN", "CHAI POINT", "INDIAN COFFEE HOUSE"]
            )
            bank(day, self._upi(cafe),
                 -self._around(260, 0.5))  # fmt: skip
        for day in self._days(month, rand.randint(1, 2)):
            bank(day, f"ATW-416021XXXXXX8830-S1ANMG21-BENGALURU-{self._ref()[:6]}",
                 -rand.choice([1000, 2000, 3000]) * 100)  # fmt: skip

        # The card runs from the 1st to the end of the month and is paid on the next 18th.
        before = len(self.card)
        for day in self._days(month, rand.randint(5, 9)):
            card(day, rand.choice(["SWIGGY BANGALORE IN", "ZOMATO LTD GURGAON IN"]),
                 -self._around(430, 0.5))  # fmt: skip
        for day in self._days(month, rand.randint(1, 4)):
            card(day, rand.choice(["AMAZON PAY INDIA PVT LTD", "FLIPKART INTERNET PVT",
                                   "DECATHLON SPORTS INDIA"]),
                 -self._around(1700, 0.7))  # fmt: skip
        for day in self._days(month, 2):
            card(day, "DMART AVENUE SUPERMARTS", -self._around(2300, 0.4))
        card(on(11), "NETFLIX COM MUMBAI IN", -(649_00 if index < 10 else 699_00))
        card(on(14), "SPOTIFY SI MUMBAI IN", -119_00)
        if index % 4 == 1:
            card(on(21), "APOLLO PHARMACY BENGALURU", -self._around(900, 0.5))
        if start.month in (10, 11):
            card(on(16), "MYNTRA DESIGNS PVT LTD", -self._around(5200, 0.3))
        if start.month in (5, 12):
            card(on(12), "INDIGO AIRLINES GURGAON", -self._around(9800, 0.2))
            card(on(24), "HOTEL SEA BREEZE GOKARNA", -self._around(7400, 0.2))
        if index % 5 == 3:
            card(on(26), "AMAZON PAY INDIA PVT LTD REFUND", self._around(1200, 0.4))
        return max(
            0, -sum(entry.paise for entry in self.card[before:] if "PAYMENT" not in entry.text)
        )


def _rupees(paise: int) -> str:
    return f"{paise // 100}.{paise % 100:02d}"


def bank_csv(entries: list[Entry], opening: int) -> bytes:
    """Separate debit and credit columns, details above the table and a summary below it."""
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerows([["Statement of account"], ["Account", "XXXXXX8830"], []])
    writer.writerow(["Date", "Narration", "Value Dt", "Debit Amount", "Credit Amount",
                     "Chq/Ref Number", "Closing Balance"])  # fmt: skip
    balance = opening
    for index, entry in enumerate(entries, start=1):
        balance += entry.paise
        writer.writerow([
            f"{entry.day:%d/%m/%y}", entry.text, f"{entry.day:%d/%m/%y}",
            _rupees(-entry.paise) if entry.paise < 0 else "",
            _rupees(entry.paise) if entry.paise > 0 else "",
            f"{index:012d}", _rupees(balance),
        ])  # fmt: skip
    return out.getvalue().encode()


def card_csv(entries: list[Entry]) -> bytes:
    """One amount column, where only credits carry a marker."""
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["Transaction Date", "Transaction Details", "Amount (INR)"])
    for entry in entries:
        marker = " Cr" if entry.paise > 0 else ""
        writer.writerow([f"{entry.day:%d %b %Y}", entry.text, _rupees(abs(entry.paise)) + marker])
    return out.getvalue().encode()


def load_demo(session: Session, today: date) -> None:
    """Fill an empty database with accounts, fourteen months of statements and some budgets."""
    if session.scalar(select(Account.id).limit(1)) is not None:
        raise Invalid("This database already has accounts. The demo needs an empty one.")
    data = Generator(today)
    bank = Account(name=BANK, kind="bank", opening_paise=OPENING)
    card = Account(name=CARD, kind="card")
    session.add_all([bank, card])
    session.flush()
    ids = {c.name: c.id for c in session.scalars(select(Category))}
    # Choices a person would have made by now. One cafe is left for them to sort out.
    for position, (merchant, category) in enumerate(
        [
            ("Vidyarthi Bhavan", "Eating out"),
            ("Indian Coffee House", "Eating out"),
            ("Sri Lakshmi Stores", "Groceries"),
            ("Hotel Sea Breeze Gokarna", "Travel"),
        ],
        start=-4,
    ):
        session.add(
            Rule(position=position, match="merchant", pattern=merchant, category_id=ids[category])
        )
    session.flush()
    commit_import(session, bank.id, "savings-demo.csv", bank_csv(data.bank, OPENING))
    commit_import(session, card.id, "card-demo.csv", card_csv(data.card))

    start = shift(month_of(today), -5)
    for name, rupees, rollover in [
        ("Rent", 24_000, False), ("Groceries", 9_000, False), ("Eating out", 5_000, False),
        ("Shopping", 6_500, True), ("Transport", 1_000, False), ("Entertainment", 1_000, False),
        ("Travel", 4_000, True), ("Utilities", 1_500, False),
    ]:  # fmt: skip
        set_budget(session, ids[name], start, rupees * 100, rollover)

    _add_wealth(session, today)

    # One supermarket bill that was part household shopping.
    bill = session.scalars(
        select(Transaction)
        .where(Transaction.merchant == "Dmart Avenue Supermarts")
        .order_by(Transaction.date.desc())
    ).first()
    if bill is not None:
        towels = -600_00
        split_transaction(
            session,
            bill,
            [(ids["Groceries"], bill.amount_paise - towels), (ids["Shopping"], towels)],
        )


def _add_wealth(session: Session, today: date) -> None:
    fund = Holding(name="Index fund", kind="asset")
    loan = Holding(name="Education loan", kind="debt")
    rand = random.Random(11)
    value, owed = 1_42_000_00, 2_60_000_00
    for month in month_range(shift(month_of(today), -13), month_of(today)):
        value = round(value * (1 + rand.uniform(-0.025, 0.035)) / 100) * 100 + 10_000_00
        owed -= 7_500_00
        day = min(last_day(month), today)
        fund.values.append(Valuation(date=day, value_paise=value))
        loan.values.append(Valuation(date=day, value_paise=owed))

    this_month = month_of(today)
    trip = Goal(name="Ladakh trip", target_paise=80_000_00, due=last_day(shift(this_month, 6)))
    cushion = Goal(name="Emergency fund", target_paise=3_00_000_00)
    for back in range(5, 0, -1):
        day = last_day(shift(this_month, -back))
        trip.entries.append(GoalEntry(date=day, amount_paise=7_000_00))
        cushion.entries.append(GoalEntry(date=day, amount_paise=15_000_00))
    session.add_all([fund, loan, trip, cushion])
    session.flush()
