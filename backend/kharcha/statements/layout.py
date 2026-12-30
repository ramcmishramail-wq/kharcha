"""Finding the table inside a statement.

Banks put account details above the table, a summary below it, and each names its columns
differently. Rather than keep one template per bank, we look for the row that reads like a header.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

HEADER_SEARCH_ROWS = 60

# In order of preference: a file with both a transaction date and a value date uses the first.
ALIASES: dict[str, tuple[str, ...]] = {
    "date": (
        "txndate", "transactiondate", "trandate", "date", "postingdate", "posteddate",
        "bookingdate", "valuedate", "valuedt",
    ),
    "description": (
        "narration", "transactionremarks", "particulars", "transactiondetails",
        "transactiondescription", "description", "details", "remarks", "merchant", "payee",
    ),
    "debit": (
        "withdrawalamt", "withdrawalamount", "withdrawalamountinr", "withdrawals", "withdrawal",
        "debitamount", "debitamt", "debitamountinr", "debit", "debits", "dr", "paidout",
        "moneyout",
    ),
    "credit": (
        "depositamt", "depositamount", "depositamountinr", "deposits", "deposit",
        "creditamount", "creditamt", "creditamountinr", "credit", "credits", "cr", "paidin",
        "moneyin",
    ),
    "amount": (
        "amount", "amountinr", "amountrs", "transactionamount", "transactionamountinr", "txnamount",
    ),
    "side": ("drcr", "crdr", "debitcredit", "creditdebit", "transactiontype", "type"),
    "balance": (
        "closingbalance", "balance", "balanceinr", "runningbalance", "availablebalance", "bal",
        "closingbalanceinr",
    ),
}  # fmt: skip


@dataclass(frozen=True)
class Layout:
    header_row: int
    columns: dict[str, int]

    def cell(self, row: list[str], field: str) -> str:
        index = self.columns.get(field)
        return row[index].strip() if index is not None and index < len(row) else ""


def _key(text: str) -> str:
    return re.sub(r"[^a-z]", "", text.lower())


def signature(header: list[str]) -> str:
    """The same for every file one bank makes of one kind, whatever month it covers."""
    return "|".join(_key(cell) for cell in header)


def _match_header(row: list[str]) -> dict[str, int] | None:
    keys = [_key(cell) for cell in row]
    columns: dict[str, int] = {}
    for field, aliases in ALIASES.items():
        for alias in aliases:
            if alias in keys:
                columns[field] = keys.index(alias)
                break
    has_money = "amount" in columns or ("debit" in columns and "credit" in columns)
    return columns if {"date", "description"} <= columns.keys() and has_money else None


def find_layout(rows: list[list[str]]) -> Layout | None:
    for index, row in enumerate(rows[:HEADER_SEARCH_ROWS]):
        if columns := _match_header(row):
            return Layout(index, columns)
    return None
