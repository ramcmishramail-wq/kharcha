"""Money is stored as a whole number of paise. Floats never touch an amount."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

# Banks print "Rs1200", "500.00Cr" and "500.00 D", so a digit may touch these but a letter may not.
_CURRENCY = re.compile(r"₹|(?<![A-Z])(RS\.?|INR)(?![A-Z])", re.IGNORECASE)
_SIDE = re.compile(r"\(?(?<![A-Z])(DR|CR|DEBIT|CREDIT|D|C)(?![A-Z])\.?\)?", re.IGNORECASE)
_NUMBER = re.compile(r"\d[\d,]*(\.\d+)?|\.\d+")
_BLANK = {"", "-", "--", "NA", "N/A", "NIL"}


class AmountError(ValueError):
    """The text is not an amount we are willing to guess at."""


def parse_amount(text: str) -> tuple[int, str | None] | None:
    """Read an amount as printed on a statement.

    Returns ``(signed paise, side)``, where side is ``"DR"``, ``"CR"`` or ``None`` when the text
    carries no marker. The marker does not change the sign: whether "Dr" means money out depends
    on the column it sits in. Returns ``None`` for an empty cell.
    """
    raw = text.strip()
    if raw.upper() in _BLANK:
        return None

    side: str | None = None
    if match := _SIDE.search(raw):
        side = "DR" if match.group(1).upper().startswith("D") else "CR"
        raw = _SIDE.sub("", raw, count=1)

    cleaned = _CURRENCY.sub("", raw).replace(" ", "").replace("\u00a0", "")
    negative = False
    if cleaned.startswith("(") and cleaned.endswith(")"):
        negative, cleaned = True, cleaned[1:-1]
    if cleaned[:1] in "+-−":
        negative, cleaned = cleaned[:1] != "+", cleaned[1:]
    elif cleaned.endswith("-"):
        negative, cleaned = True, cleaned[:-1]

    if not _NUMBER.fullmatch(cleaned):
        raise AmountError(f"not an amount: {text.strip()!r}")
    try:
        paise = Decimal(cleaned.replace(",", "")) * 100
    except InvalidOperation as exc:  # pragma: no cover - the pattern above rules this out
        raise AmountError(f"not an amount: {text.strip()!r}") from exc
    if paise != paise.to_integral_value():
        raise AmountError(f"more than two decimal places: {text.strip()!r}")
    return (-int(paise) if negative else int(paise)), side


def format_inr(paise: int) -> str:
    """Format with Indian digit grouping: 12345678 paise becomes ``₹1,23,456.78``."""
    sign = "-" if paise < 0 else ""
    rupees, rest = divmod(abs(paise), 100)
    digits = str(rupees)
    head, tail = digits[:-3], digits[-3:]
    groups: list[str] = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return f"{sign}₹{','.join([*groups, tail])}.{rest:02d}"


def to_plain(paise: int) -> str:
    """Format for a CSV cell: ``-1234.50``."""
    sign = "-" if paise < 0 else ""
    return f"{sign}{abs(paise) // 100}.{abs(paise) % 100:02d}"
