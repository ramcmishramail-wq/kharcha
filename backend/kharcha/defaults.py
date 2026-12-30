"""The categories and rules a new database starts with. All of them can be changed in the app."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from kharcha.models import Category, Rule

CATEGORIES: dict[str, list[str]] = {
    "expense": [
        "Rent", "Groceries", "Eating out", "Transport", "Fuel", "Utilities", "Phone and internet",
        "Shopping", "Entertainment", "Health", "Travel", "Education", "Insurance", "Fees",
        "Cash", "Gifts", "Other",
    ],
    "income": ["Salary", "Interest", "Other income"],
    "transfer": ["Transfers", "Investments"],
}  # fmt: skip

# Category, direction, and text to look for in the narration. Order matters: the first match wins.
RULES: list[tuple[str, str, list[str]]] = [
    ("Interest", "in", ["INT.PD", "INTEREST PAID", "INTEREST CREDIT"]),
    ("Salary", "in", ["SALARY"]),
    ("Cash", "out", ["ATM WDL", "ATW-", "NWD-", "CASH WITHDRAWAL"]),
    ("Rent", "out", ["RENT"]),
    (
        "Groceries",
        "any",
        ["JIOMART", "BIGBASKET", "BLINKIT", "ZEPTO", "DMART", "INSTAMART", "RELIANCE FRESH"],
    ),
    ("Eating out", "any", ["SWIGGY", "ZOMATO", "STARBUCKS", "DOMINOS", "CAFE COFFEE DAY"]),
    (
        "Transport",
        "any",
        ["UBER", "OLA CABS", "RAPIDO", "NAMMA METRO", "DELHI METRO", "METRO RAIL", "DMRC"],
    ),
    ("Fuel", "any", ["INDIAN OIL", "HPCL", "BHARAT PETROLEUM", "SHELL"]),
    ("Utilities", "any", ["ELECTRICITY", "BESCOM", "TATA POWER", "INDANE", "MAHANAGAR GAS"]),
    ("Phone and internet", "any", ["AIRTEL", "JIO", "VODAFONE", "ACT FIBERNET"]),
    ("Entertainment", "any", ["NETFLIX", "SPOTIFY", "HOTSTAR", "BOOKMYSHOW", "PVR"]),
    ("Shopping", "any", ["AMAZON", "FLIPKART", "MYNTRA", "AJIO", "DECATHLON"]),
    ("Health", "any", ["APOLLO", "PHARMEASY", "PRACTO", "1MG"]),
    ("Travel", "any", ["IRCTC", "INDIGO", "MAKEMYTRIP", "REDBUS"]),
    ("Investments", "any", ["ZERODHA", "GROWW", "MUTUAL FUND", "SIP "]),
    ("Fees", "out", ["CHARGES", "ANNUAL FEE", "GST ON"]),
]


def add_defaults(session: Session) -> bool:
    """Fill an empty database. Does nothing once any category exists."""
    if session.scalar(select(Category.id).limit(1)) is not None:
        return False
    by_name: dict[str, Category] = {}
    for kind, names in CATEGORIES.items():
        for name in names:
            by_name[name] = Category(name=name, kind=kind)
            session.add(by_name[name])
    session.flush()
    position = 0
    for name, direction, patterns in RULES:
        for pattern in patterns:
            position += 1
            session.add(
                Rule(
                    position=position,
                    match="contains",
                    pattern=pattern,
                    direction=direction,
                    category_id=by_name[name].id,
                )
            )
    session.flush()
    return True
