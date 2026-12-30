"""Rebuilding the table in a PDF.

A PDF holds words at positions, with no notion of a row or a column. When the statement draws lines
around its cells those lines are followed. Otherwise the header row shows where the columns are, and
each piece of text goes to the column it lines up with best.
"""

from __future__ import annotations

import io
import math
import re
from dataclasses import dataclass
from typing import Any

import pdfplumber
from pdfminer.pdfdocument import PDFPasswordIncorrect

from kharcha.money import AmountError, parse_amount
from kharcha.statements.layout import Layout, find_layout
from kharcha.statements.tables import NO_TABLE, PasswordNeeded, StatementError, Table

MAX_PAGES = 200
_MONEY_FIELDS = ("debit", "credit", "amount", "balance")
_HAS_DAY = re.compile(r"\d{1,4}[-/. ](\d{1,2}|[A-Za-z]{3,9})[-/., ]")


@dataclass(frozen=True)
class Piece:
    """Words that belong together because hardly any space separates them."""

    text: str
    left: float
    right: float


@dataclass(frozen=True)
class Line:
    pieces: list[Piece]
    top: float
    height: float

    @property
    def joining_gap(self) -> float:
        """The widest space that still joins two words.

        It is measured in letters and not points, because a space in a typewriter face is as wide as
        a letter. Columns stand further apart than that.
        """
        letters = sum(len(piece.text) for piece in self.pieces)
        return 1.3 * sum(piece.right - piece.left for piece in self.pieces) / letters


def read_pdf(data: bytes, password: str | None) -> Table:
    try:
        with pdfplumber.open(io.BytesIO(data), password=password or "") as document:
            if len(document.pages) > MAX_PAGES:
                raise StatementError(f"This PDF has more than {MAX_PAGES} pages.")
            if table := _ruled(document) or _aligned(document):
                return table
            if any(page.chars for page in document.pages):
                raise StatementError(NO_TABLE)
    except StatementError:
        raise
    except Exception as exc:  # a malformed file can fail almost anywhere, even while closing
        if exc.args and isinstance(exc.args[0], PDFPasswordIncorrect):
            raise PasswordNeeded(
                "That password does not open this PDF."
                if password
                else "This PDF is locked. Enter the password your bank gave for it."
            ) from exc
        raise StatementError("This PDF is damaged and cannot be read.") from exc
    raise StatementError(
        "This PDF is a scan, so it holds a picture and no text. Download the statement from "
        "your bank's website instead."
    )


# Tables with lines drawn around the cells


def _ruled(document: Any) -> Table | None:
    rows: list[list[str]] = []
    places: list[str] = []
    layout: Layout | None = None
    width = 0
    for page in document.pages:
        number = 0
        for grid in page.extract_tables():
            cells = [[" ".join((cell or "").split()) for cell in row] for row in grid]
            if layout is None:
                layout = find_layout(cells)
                if layout is None:
                    continue
                width = len(cells[layout.header_row])
            elif len(cells[0]) != width:
                # A different table, such as a summary of charges.
                continue
            if any(_holds_many_amounts(cell) for row in grid for cell in row):
                # Lines between the columns but not between the transactions, so that one tall
                # cell holds them all. Alignment has to tell them apart.
                return None
            for row in cells:
                number += 1
                rows.append(row)
                places.append(f"page {page.page_number}, row {number}")
        page.close()
    return Table(rows, places, layout) if layout else None


def _holds_many_amounts(cell: str | None) -> bool:
    return cell is not None and sum(map(_is_amount, cell.split("\n"))) > 1


# Tables held together by alignment alone


def _aligned(document: Any) -> Table | None:
    rows: list[list[str]] = []
    places: list[str] = []
    header: list[Piece] | None = None
    layout: Layout | None = None
    repeated: set[str] = set()
    for page in document.pages:
        lines = _lines(page)
        page.close()
        start = 0
        if header is None or layout is None:
            found = _find_header(lines)
            if found is None:
                continue
            header, layout, first, start = found
            repeated = {_line_key(line) for line in lines[first:start]}
            rows.append([piece.text for piece in header])
            places.append(f"page {page.page_number}, header")
        lines = [line for line in lines[start:] if _line_key(line) not in repeated]
        description = layout.columns["description"]
        number = 0
        previous: Line | None = None
        waiting: list[str] = []
        for index, line in enumerate(lines):
            row = _place(line, header, layout)
            has_money = any(layout.cell(row, field) for field in _MONEY_FIELDS)
            if _HAS_DAY.match(layout.cell(row, "date") + " ") or has_money:
                row[description] = " ".join([*waiting, row[description]]).strip()
                previous, waiting = line, []
            else:
                # Some banks print the date halfway down a tall narration, so a line of text may
                # belong to the row above or below. The nearer one has it.
                above = _step(previous, line)
                below = _step(line, lines[index + 1] if index + 1 < len(lines) else None)
                filled = [column for column, cell in enumerate(row) if cell]
                if filled == [description] and below < 0.9 * above:
                    waiting.append(row[description])
                    previous = None
                    continue
                waiting = []
                if above == math.inf:
                    # Page numbers, addresses and advertisements, close to no transaction.
                    previous = None
                    continue
                # The narration carries on. Only the text matters, wherever it sits.
                row = [""] * len(header)
                row[description] = " ".join(piece.text for piece in line.pieces)
                previous = line
            number += 1
            rows.append(row)
            places.append(f"page {page.page_number}, row {number}")
    return Table(rows, places, layout) if layout else None


def _step(upper: Line | None, lower: Line | None) -> float:
    """How far apart two lines are, or infinitely far when they cannot belong together."""
    if upper is None or lower is None:
        return math.inf
    step = lower.top - upper.top
    return step if step <= 1.9 * upper.height else math.inf


def _line_key(line: Line) -> str:
    return "".join(piece.text for piece in line.pieces).casefold()


def _lines(page: Any) -> list[Line]:
    """Group the words of a page into lines, and close neighbours into pieces."""
    words = page.extract_words(x_tolerance=1.5, y_tolerance=2, keep_blank_chars=False)
    groups: list[list[Any]] = []
    for word in sorted(words, key=lambda w: (w["bottom"], w["x0"])):
        if groups and abs(groups[-1][0]["bottom"] - word["bottom"]) <= 2.5:
            groups[-1].append(word)
        else:
            groups.append([word])
    lines = []
    for group in groups:
        group.sort(key=lambda w: w["x0"])
        height = max(w["bottom"] - w["top"] for w in group)
        pieces = [Piece(w["text"], w["x0"], w["x1"]) for w in group]
        lines.append(Line(pieces, group[0]["top"], height))
    return lines


def _join(words: list[Piece], widest_gap: float, starts: list[float] | None = None) -> list[Piece]:
    """Join words that are close, but never across the left edge of a column."""
    pieces: list[Piece] = []
    for word in words:
        at_column = any(abs(word.left - start) <= 1.5 for start in starts or [])
        if pieces and word.left - pieces[-1].right <= widest_gap and not at_column:
            last = pieces[-1]
            pieces[-1] = Piece(f"{last.text} {word.text}", last.left, word.right)
        else:
            pieces.append(word)
    return pieces


def _find_header(lines: list[Line]) -> tuple[list[Piece], Layout, int, int] | None:
    """Look for the header on one line, or spread over two or three.

    A tall header can make sense from its first line alone, so of the readings that start on the
    same line the one that names the most columns wins.
    """
    cells = [_join(line.pieces, line.joining_gap) for line in lines]
    for start in range(len(lines)):
        best: tuple[list[Piece], Layout, int, int] | None = None
        for end in range(start + 1, min(start + 3, len(lines)) + 1):
            merged = _stack(cells[start:end])
            layout = find_layout([[piece.text for piece in merged]])
            if layout and (best is None or len(layout.columns) > len(best[1].columns)):
                best = merged, layout, start, end
        if best:
            return best
    return None


def _stack(layers: list[list[Piece]]) -> list[Piece]:
    """Combine pieces that sit above one another, as in "Withdrawal" over "Amount"."""
    merged: list[Piece] = []
    for piece in (piece for layer in layers for piece in layer):
        for index, above in enumerate(merged):
            if piece.left < above.right and above.left < piece.right:
                merged[index] = Piece(
                    f"{above.text} {piece.text}",
                    min(above.left, piece.left),
                    max(above.right, piece.right),
                )
                break
        else:
            merged.append(piece)
    return sorted(merged, key=lambda piece: piece.left)


def _is_amount(text: str) -> bool:
    try:
        return parse_amount(text) is not None
    except AmountError:
        return False


def _place(line: Line, header: list[Piece], layout: Layout) -> list[str]:
    """Give each piece of a line to a column.

    Text lines up with its header on the left and numbers on the right, so the nearest of the two
    edges or the centres decides.
    """
    row: list[list[str]] = [[] for _ in header]
    description = layout.columns["description"]
    money = {layout.columns[field] for field in _MONEY_FIELDS if field in layout.columns}
    first_money = min(header[index].left for index in money)

    def distance(piece: Piece, column: Piece) -> float:
        return min(
            abs(piece.left - column.left),
            abs(piece.right - column.right),
            abs((piece.left + piece.right) - (column.left + column.right)) / 2,
        )

    starts = [column.left for column in header]
    for piece in _join(line.pieces, line.joining_gap, starts):
        best = min(range(len(header)), key=lambda index: distance(piece, header[index]))
        if best in money and not _is_amount(piece.text) and piece.left < first_money:
            # A narration long enough to reach under the amounts is still a narration.
            best = description
        row[best].append(piece.text)
    return [" ".join(parts) for parts in row]
