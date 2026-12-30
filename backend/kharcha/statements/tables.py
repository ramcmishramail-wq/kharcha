"""Getting a grid of text out of a file, whatever kind of file it is.

What a file is called says little: several banks serve a web page or tab-separated text with an
``.xls`` name. The first bytes decide instead.
"""

from __future__ import annotations

import csv
import io
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from html.parser import HTMLParser
from typing import Any, Literal

import openpyxl
import xlrd
from xlrd.biffh import XLRDError

from kharcha.statements.layout import Layout, find_layout

# A small zip can unpack into something enormous.
MAX_UNPACKED_BYTES = 100 * 1024 * 1024
MAX_ROWS = 50_000

NO_TABLE = (
    "No transaction table found. The file needs a header row with a date, a description, "
    "and either an amount or separate debit and credit columns."
)

LOCKED_WORKBOOK = (
    "This workbook is locked with a password. Open it in Excel, save a copy without the "
    "password, and import that."
)


class StatementError(ValueError):
    """The file as a whole cannot be read. The message is written for the person."""


class PasswordNeeded(StatementError):
    """The file is locked, and the password is missing or wrong."""


@dataclass(frozen=True)
class Table:
    """Rows of text, and where each one is found, in words a person can follow."""

    rows: list[list[str]]
    places: list[str]
    layout: Layout

    @property
    def header(self) -> list[str]:
        return self.rows[self.layout.header_row]


def read_table(data: bytes, password: str | None = None) -> Table:
    if data.startswith(b"%PDF"):
        # Imported late because it is slow to load and most files do not need it.
        from kharcha.statements.pdf import read_pdf

        return read_pdf(data, password)
    if data.startswith(b"PK\x03\x04"):
        return _first_with_layout(_undamaged(_xlsx_sheets(data)))
    if data.startswith(b"\xd0\xcf\x11\xe0"):
        return _first_with_layout(_undamaged(_xls_sheets(data)))
    text = _decode(data)
    if text.lstrip()[:1] == "<":
        return _first_with_layout(_html_tables(text))
    return _delimited(text)


def _numbered(rows: list[list[str]], word: str) -> tuple[list[list[str]], list[str]]:
    return rows, [f"{word} {number}" for number in range(1, len(rows) + 1)]


def _first_with_layout(grids: Iterator[list[list[str]]]) -> Table:
    """A workbook often opens with a cover sheet, so every sheet gets a look."""
    for rows in grids:
        if layout := find_layout(rows):
            return Table(*_numbered(rows, "row"), layout)
    raise StatementError(NO_TABLE)


# Text


def _decode(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        encodings = ["utf-16"]
    else:
        encodings = ["utf-8-sig", "cp1252"]
    for encoding in encodings:
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise StatementError(
        "This kind of file cannot be read. Use a CSV, Excel or PDF statement from your bank."
    )


def _delimited(text: str) -> Table:
    """Try each separator and keep the first that reveals a header row."""
    for delimiter in ",\t;|":
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
        try:
            rows = list(reader)
        except csv.Error:
            continue
        if layout := find_layout(rows):
            return Table(*_numbered(rows, "line"), layout)
    raise StatementError(NO_TABLE)


class _TableParser(HTMLParser):
    """Collects the cells of every table, ignoring how tables are nested."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[str]] = []
        self._cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "tr":
            self.rows.append([])
        elif tag in ("td", "th"):
            self._finish()
            self._cell = []
        elif tag == "br" and self._cell is not None:
            self._cell.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("td", "th", "tr", "table"):
            self._finish()

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)

    def _finish(self) -> None:
        if self._cell is not None and self.rows:
            self.rows[-1].append(" ".join("".join(self._cell).split()))
        self._cell = None


def _html_tables(text: str) -> Iterator[list[list[str]]]:
    parser = _TableParser()
    parser.feed(text)
    parser.close()
    yield parser.rows


# Workbooks


def _undamaged(sheets: Iterator[list[list[str]]]) -> Iterator[list[list[str]]]:
    """Give one clear message for a broken workbook.

    The libraries raise many kinds of error for one, some of them only when they reach the sheet
    where the damage is.
    """
    try:
        yield from sheets
    except StatementError:
        raise
    except Exception as exc:
        raise StatementError("This Excel file is damaged or is not a workbook.") from exc


def cell_text(value: Any) -> str:
    """Write a cell the way a statement would print it."""
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float):
        # Excel keeps 80578.1 as 80578.10000000001. Six decimals removes that noise, and still
        # shows a third decimal place that really is in the file.
        return format(Decimal(repr(round(value, 6))).normalize(), "f")
    return str(value).strip()


def _xlsx_sheets(data: bytes) -> Iterator[list[list[str]]]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if sum(item.file_size for item in archive.infolist()) > MAX_UNPACKED_BYTES:
            raise StatementError("This workbook is too large to open.")
    book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        for sheet in book.worksheets:
            # The size written in the file is often wrong, which would hide most of the rows.
            sheet.reset_dimensions()
            rows: list[list[str]] = []
            for row in sheet.iter_rows(values_only=True):
                rows.append([cell_text(value) for value in row])
                if len(rows) > MAX_ROWS:
                    raise StatementError(f"This workbook has more than {MAX_ROWS:,} rows.")
            yield rows
    finally:
        book.close()


def _xls_sheets(data: bytes) -> Iterator[list[list[str]]]:
    # A password turns either kind of workbook into this container, with a tell-tale stream name.
    if "EncryptedPackage".encode("utf-16-le") in data:
        raise StatementError(LOCKED_WORKBOOK)
    try:
        # Left alone, xlrd prints its doubts about a file straight to the terminal.
        book = xlrd.open_workbook(file_contents=data, on_demand=True, logfile=io.StringIO())
    except XLRDError as exc:
        if "encrypted" not in str(exc).lower():
            raise
        raise StatementError(LOCKED_WORKBOOK) from exc
    for index in range(book.nsheets):
        sheet = book.sheet_by_index(index)
        yield [
            [_xls_cell(sheet.cell(row, column), book.datemode) for column in range(sheet.ncols)]
            for row in range(sheet.nrows)
        ]


def _xls_cell(cell: Any, datemode: Literal[0, 1]) -> str:
    if cell.ctype == xlrd.XL_CELL_DATE:
        return cell_text(xlrd.xldate_as_datetime(cell.value, datemode))
    if cell.ctype in (xlrd.XL_CELL_ERROR, xlrd.XL_CELL_BOOLEAN):
        return ""
    return cell_text(cell.value)
