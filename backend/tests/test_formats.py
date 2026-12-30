from __future__ import annotations

import io
from datetime import date

import openpyxl
import pytest
from reportlab.pdfgen.canvas import Canvas
from writers import FORMATS, pdf_plain

from conftest import SAMPLES, Api
from kharcha.demo import Generator
from kharcha.statements import PasswordNeeded, StatementError, parse_statement
from kharcha.statements.tables import cell_text

OPENING = 85_000_00
# Four months is over a hundred rows, and several pages in the PDFs.
ENTRIES = Generator(date(2026, 6, 30), months=4).bank


def letters(text: str) -> str:
    """Wrapping can add a space in the middle of a long reference, which does no harm."""
    return "".join(text.split())


@pytest.mark.parametrize("name", FORMATS)
def test_every_format_gives_the_same_transactions(name: str) -> None:
    result = parse_statement(FORMATS[name](ENTRIES, OPENING))
    assert result.unreadable == []
    assert [(r.date, r.amount_paise) for r in result.rows] == [(e.day, e.paise) for e in ENTRIES]
    assert [letters(r.description) for r in result.rows] == [letters(e.text) for e in ENTRIES]
    assert result.balance_check
    assert (result.balance_check.checked, result.balance_check.broken_places) == (
        len(ENTRIES) - 1,
        [],
    )


def test_places_are_ones_a_person_can_find() -> None:
    rows = parse_statement(FORMATS["pdf ruled"](ENTRIES, OPENING)).rows
    assert rows[0].place == "page 1, row 2"
    assert rows[-1].place.startswith("page ")
    assert parse_statement(FORMATS["xlsx"](ENTRIES, OPENING)).rows[0].place == "row 4"


def test_locked_pdf() -> None:
    data = pdf_plain(ENTRIES[:5], OPENING, password="open sesame")
    with pytest.raises(PasswordNeeded, match="Enter the password"):
        parse_statement(data)
    with pytest.raises(PasswordNeeded, match="does not open"):
        parse_statement(data, password="wrong")
    assert len(parse_statement(data, password="open sesame").rows) == 5


def test_scanned_and_unrelated_pdfs() -> None:
    def page(text: str | None) -> bytes:
        out = io.BytesIO()
        canvas = Canvas(out)
        if text:
            canvas.drawString(50, 700, text)
        canvas.showPage()
        canvas.save()
        return out.getvalue()

    with pytest.raises(StatementError, match="scan"):
        parse_statement(page(None))
    with pytest.raises(StatementError, match="No transaction table"):
        parse_statement(page("Dear customer, happy new year"))


def test_cut_short_files_are_refused_politely() -> None:
    for name in ("xlsx", "xls", "pdf ruled"):
        data = FORMATS[name](ENTRIES, OPENING)
        with pytest.raises(StatementError):
            parse_statement(data[: len(data) // 3])


def test_oversized_workbooks_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("kharcha.statements.tables.MAX_UNPACKED_BYTES", 1000)
    with pytest.raises(StatementError, match="too large"):
        parse_statement(FORMATS["xlsx"](ENTRIES, OPENING))


def test_numbers_lose_their_binary_noise_but_nothing_else() -> None:
    assert cell_text(80578.10000000001) == "80578.1"
    assert cell_text(0.1 + 0.2) == "0.3"
    assert cell_text(100.0) == "100"
    assert cell_text(12.345) == "12.345"


def test_dates_excel_misread_are_reported() -> None:
    """Excel set to American dates turns 03/04 into 4 March and leaves 25/04 as text."""
    book = openpyxl.Workbook()
    for row in (
        ["Date", "Description", "Amount"],
        [date(2026, 3, 4), "WRONG", -10],
        ["25/04/2026", "RIGHT", -20],
        ["26/04/2026", "RIGHT", -30],
    ):
        book.active.append(row)
    out = io.BytesIO()
    book.save(out)
    result = parse_statement(out.getvalue())
    assert [r.description for r in result.rows] == ["RIGHT", "RIGHT"]
    assert [r.place for r in result.unreadable] == ["row 2"]


@pytest.mark.parametrize(
    ("name", "rows", "password"),
    [
        ("savings.xlsx", 9, None),
        ("savings-old.xls", 9, None),
        ("savings-web-page.xls", 9, None),
        ("savings-ruled.pdf", 9, None),
        ("savings-locked.pdf", 9, "sample1234"),
    ],
)
def test_samples(name: str, rows: int, password: str | None) -> None:
    result = parse_statement((SAMPLES / name).read_bytes(), password=password)
    original = parse_statement((SAMPLES / "savings-debit-credit.csv").read_bytes())
    assert len(result.rows) == rows
    assert result.balance_check and result.balance_check.broken_places == []
    assert [(r.date, r.amount_paise) for r in result.rows] == [
        (r.date, r.amount_paise) for r in original.rows
    ]


def test_the_same_statement_in_another_format_adds_nothing(api: Api) -> None:
    bank = api.account()
    api.sample(bank, "savings-debit-credit.csv")
    for name in ("savings.xlsx", "savings-old.xls"):
        again = api.upload(bank, (SAMPLES / name).read_bytes())
        assert "already been imported" in again.json()["detail"], name


def test_upload_with_a_password(api: Api) -> None:
    bank = api.account()
    data = (SAMPLES / "savings-locked.pdf").read_bytes()
    assert api.upload(bank, data).status_code == 423
    response = api.client.post(
        "/api/imports",
        data={"account_id": bank, "password": "sample1234"},
        files={"file": ("statement.pdf", data)},
    )
    assert (response.status_code, response.json()["added"]) == (201, 9)
