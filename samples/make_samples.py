"""Write the Excel and PDF samples from the CSV one: ``python samples/make_samples.py``."""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent / "backend" / "tests"))

import writers  # noqa: E402

from kharcha.demo import Entry  # noqa: E402
from kharcha.statements import parse_statement  # noqa: E402

rows = parse_statement((HERE / "savings-debit-credit.csv").read_bytes()).rows
entries = [Entry(row.date, row.description, row.amount_paise) for row in rows]
opening = (rows[0].balance_paise or 0) - rows[0].amount_paise

for name, data in {
    "savings.xlsx": writers.xlsx(entries, opening),
    "savings-old.xls": writers.xls(entries, opening),
    "savings-web-page.xls": writers.html(entries, opening),
    "savings-ruled.pdf": writers.pdf_ruled(entries, opening),
    "savings-locked.pdf": writers.pdf_plain(entries, opening, password="sample1234"),
}.items():
    (HERE / name).write_bytes(data)
    print(f"{name}: {len(data):,} bytes")
