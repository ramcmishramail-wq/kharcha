"""Finding the shop inside a bank narration.

``UPI-SWIGGY-SWIGGY8@YBL-YESB0YBLUPI-412233445566-PAYMENT`` is Swiggy. The narration is a list of
fields in an order that differs by bank, so instead of parsing each format we throw away every
field that is clearly not a name and keep the first one left.
"""

from __future__ import annotations

import re

_CHANNELS = {
    "UPI", "POS", "NEFT", "IMPS", "RTGS", "ACH", "NACH", "ECS", "ATM", "ATW", "NWD", "EAW", "VPS",
    "IB", "MB", "BIL", "BILLPAY", "INB", "MMT", "ECOM", "PCD", "SI", "TPT", "CMS", "EMI", "INF",
    "PUR", "DEBIT", "CARD", "DR", "CR", "D", "C", "P2A", "P2M", "PAY", "PAYMENT", "ONLINE",
    "TRANSFER", "TO", "BY", "FROM", "TXN", "REF", "NO", "VIA", "COLLECT", "MANDATE", "INR",
    "VIN", "IIN", "VSI", "ONL", "NFS",
}  # fmt: skip
_IFSC = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")
_NOISE_WORD = re.compile(r"^(?=.*\d)[A-Z0-9]{5,}$|^[X*]+\d*$|^\d+$|^\d+X+\d+$")
_SUFFIXES = {
    "PVT", "LTD", "LIMITED", "PRIVATE", "INDIA", "IN", "COM", "LLP", "MUMBAI", "BANGALORE",
    "BENGALURU", "DELHI", "PUNE", "CHENNAI", "HYDERABAD", "GURGAON", "WWW", "REFUND",
}  # fmt: skip


def _clean_field(field: str) -> str:
    if "@" in field or _IFSC.match(field.strip()):
        return ""
    words = [w for w in re.split(r"[^A-Z0-9&']+", field) if w]
    words = [w for w in words if not _NOISE_WORD.match(w)]
    while words and words[0] in _CHANNELS:
        words.pop(0)
    while len(words) > 1 and words[-1] in _SUFFIXES | _CHANNELS and words[-2] != "OF":
        words.pop()
    return " ".join(words) if any(len(w) > 1 for w in words) else ""


def merchant_name(description: str) -> str:
    """The best guess at who was paid, such as ``Swiggy``. Falls back to the narration."""
    text = description.upper()
    if re.search(r"\b(ATM|ATW|NWD|EAW)\b|CASH WITHDRAWAL|CASH WDL", text):
        return "ATM withdrawal"
    if re.search(r"CREDIT CARD|PAYMENT (RECEIVED|THANK)", text):
        return "Card payment"
    if re.search(r"\bINT(EREST)?\W*(PAID|PD|CREDIT)\b", text):
        return "Interest"
    for field in re.split(r"\s*[-/|:]\s*|\*", text):
        if name := _clean_field(field):
            return _title(name)[:120]
    return _title(" ".join(text.split()))[:120]


def _title(name: str) -> str:
    return " ".join(
        "of" if w == "OF" else w if len(w) <= 2 or "&" in w else w.capitalize()
        for w in name.split()
    )


def words_of(description: str) -> set[str]:
    """The words worth learning from: no channels, no reference numbers, no bank codes."""
    text = re.sub(r"[^-/| ]*@[^-/| ]*", " ", description.upper())
    words = {w for w in re.split(r"[^A-Z0-9&]+", text) if len(w) >= 3}
    return {
        w
        for w in words
        if w not in _CHANNELS | _SUFFIXES and not _NOISE_WORD.match(w) and not _IFSC.match(w)
    }
