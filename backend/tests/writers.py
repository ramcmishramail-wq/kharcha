"""Writes the same statement as each kind of file a bank might offer."""

from __future__ import annotations

import io
from collections.abc import Callable
from datetime import datetime

import openpyxl
import xlwt
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.pdfencrypt import StandardEncryption
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from kharcha.demo import Entry

HEADER = ["Date", "Narration", "Chq/Ref No.", "Withdrawal Amt.", "Deposit Amt.", "Closing Balance"]


def grouped(paise: int) -> str:
    """Western or Indian commas make no difference to the reader, so this uses the simple kind."""
    return f"{paise // 100:,}.{paise % 100:02d}"


def printed(entries: list[Entry], opening: int) -> list[list[str]]:
    rows = []
    balance = opening
    for number, entry in enumerate(entries, start=1):
        balance += entry.paise
        rows.append(
            [
                f"{entry.day:%d/%m/%Y}",
                entry.text,
                f"{number:08d}",
                grouped(-entry.paise) if entry.paise < 0 else "",
                grouped(entry.paise) if entry.paise > 0 else "",
                grouped(balance),
            ]
        )
    return rows


def _workbook_rows(entries: list[Entry], opening: int) -> list[list[object]]:
    """The way a spreadsheet stores it: real dates and floating point numbers."""
    rows: list[list[object]] = [["Statement of account"], [], [*HEADER]]
    balance = opening
    for number, entry in enumerate(entries, start=1):
        balance += entry.paise
        day = datetime(entry.day.year, entry.day.month, entry.day.day)
        out = -entry.paise / 100 if entry.paise < 0 else None
        into = entry.paise / 100 if entry.paise > 0 else None
        rows.append([day, entry.text, f"{number:08d}", out, into, balance / 100])
    return rows


def xlsx(entries: list[Entry], opening: int) -> bytes:
    book = openpyxl.Workbook()
    book.active.append(["This page only introduces the bank."])
    sheet = book.create_sheet("Transactions")
    for row in _workbook_rows(entries, opening):
        sheet.append(row)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def xls(entries: list[Entry], opening: int) -> bytes:
    book = xlwt.Workbook()
    sheet = book.add_sheet("Transactions")
    dated = xlwt.easyxf(num_format_str="DD/MM/YYYY")
    for index, row in enumerate(_workbook_rows(entries, opening)):
        for column, value in enumerate(row):
            if isinstance(value, datetime):
                sheet.write(index, column, value, dated)
            elif value is not None:
                sheet.write(index, column, value)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def html(entries: list[Entry], opening: int) -> bytes:
    """What several banks send when asked for Excel."""
    rows = [HEADER, *printed(entries, opening)]
    body = "".join(
        "<tr>" + "".join(f"<td>{cell or '&nbsp;'}</td>" for cell in row) + "</tr>" for row in rows
    )
    return f"<html><body><table><tr><td>Statement</td></tr></table><table>{body}</table>".encode()


def pdf_ruled(entries: list[Entry], opening: int) -> bytes:
    """Lines around every cell, narrations wrapped inside them, the header on every page."""
    style = getSampleStyleSheet()["BodyText"]
    style.fontSize, style.leading = 7, 8.5
    rows: list[list[object]] = [[*HEADER]]
    for row in printed(entries, opening):
        rows.append([row[0], Paragraph(row[1], style), *row[2:]])
    table = Table(rows, colWidths=[55, 200, 55, 72, 72, 76], repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                ("FONTSIZE", (0, 0), (-1, -1), 7),
                ("ALIGN", (3, 0), (-1, -1), "RIGHT"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ]
        )
    )
    out = io.BytesIO()
    heading = Paragraph("Sample Bank. Statement of account.", style)
    SimpleDocTemplate(out, pagesize=A4, title="Invented statement", invariant=1).build(
        [heading, Spacer(1, 12), table]
    )
    return out.getvalue()


def pdf_plain(
    entries: list[Entry], opening: int, password: str | None = None, font: str = "Helvetica"
) -> bytes:
    """No lines at all. The header takes two rows, and long narrations run on to a second line."""
    size = 6 if font == "Courier" else 7.5
    longest = 40
    # The left edge of text columns, and the right edge of money columns.
    edges = [36, 96, 304, 400, 475, 560]
    out = io.BytesIO()
    lock = StandardEncryption(password, canPrint=1) if password else None
    canvas = Canvas(out, pagesize=A4, encrypt=lock, invariant=1)
    canvas.setTitle("Invented statement")

    def write(row: list[str], y: float) -> None:
        for column, text in enumerate(row):
            draw = canvas.drawRightString if column >= 3 else canvas.drawString
            draw(edges[column], y, text)

    page = 0
    y = 0.0
    for row in printed(entries, opening):
        if y < 80:
            if page:
                canvas.showPage()
            page += 1
            canvas.setFont(font, size)
            canvas.drawString(36, 800, "Sample Bank Ltd, 12 Example Road")
            canvas.drawString(36, 40, f"Page {page}. This statement was made by a computer.")
            write(["Date", "Narration", "Chq/Ref", "Withdrawal", "Deposit", "Closing"], 760)
            write(["", "", "No.", "Amt.", "Amt.", "Balance"], 750)
            y = 732
        head, tail = row[1][:longest], row[1][longest:]
        write([row[0], head, *row[2:]], y)
        if tail:
            y -= size + 2
            write(["", tail, "", "", "", ""], y)
        y -= size + 7
    canvas.save()
    return out.getvalue()


def pdf_columns(entries: list[Entry], opening: int) -> bytes:
    """Lines between the columns and round the table, but none between the transactions."""
    edges = [36, 90, 290, 360, 430, 500, 565]
    longest = 38
    out = io.BytesIO()
    canvas = Canvas(out, pagesize=A4, invariant=1)

    def write(row: list[str], y: float) -> None:
        for column, text in enumerate(row):
            if column >= 3:
                canvas.drawRightString(edges[column + 1] - 3, y, text)
            else:
                canvas.drawString(edges[column] + 3, y, text)

    def finish(y: float) -> None:
        for x in edges:
            canvas.line(x, 770, x, y)
        for height in (770, 752, y):
            canvas.line(edges[0], height, edges[-1], height)
        canvas.showPage()

    y = 0.0
    for row in printed(entries, opening):
        if y < 80:
            if y:
                finish(y)
            canvas.setFont("Helvetica", 7)
            write(HEADER, 760)
            y = 740
        head, tail = row[1][:longest], row[1][longest:]
        write([row[0], head, *row[2:]], y)
        if tail:
            y -= 9
            write(["", tail], y)
        y -= 14
    finish(y)
    canvas.save()
    return out.getvalue()


def pdf_centred(entries: list[Entry], opening: int) -> bytes:
    """No lines, and the date is printed halfway down a narration that takes two of them."""
    left, right = [30, 84, 292], [410, 485, 565]
    longest = 40
    out = io.BytesIO()
    canvas = Canvas(out, pagesize=A4, invariant=1)
    y = 0.0
    for row in printed(entries, opening):
        if y < 80:
            if y:
                canvas.showPage()
            canvas.setFont("Helvetica", 7.5)
            for x, text in zip(left, HEADER[:3], strict=True):
                canvas.drawString(x, 760, text)
            for x, text in zip(right, HEADER[3:], strict=True):
                canvas.drawRightString(x, 760, text)
            y = 735
        head, tail = row[1][:longest], row[1][longest:]
        middle = y - 4.5 if tail else y
        canvas.drawString(left[1], y, head)
        if tail:
            canvas.drawString(left[1], y - 9, tail)
        canvas.drawString(left[0], middle, row[0])
        canvas.drawString(left[2], middle, row[2])
        for x, text in zip(right, row[3:], strict=True):
            canvas.drawRightString(x, middle, text)
        y -= 23 if tail else 14
    canvas.save()
    return out.getvalue()


FORMATS: dict[str, Callable[[list[Entry], int], bytes]] = {
    "xlsx": xlsx,
    "xls": xls,
    "html": html,
    "pdf ruled": pdf_ruled,
    "pdf columns": pdf_columns,
    "pdf centred": pdf_centred,
    "pdf plain": pdf_plain,
    "pdf typewriter": lambda entries, opening: pdf_plain(entries, opening, font="Courier"),
}
