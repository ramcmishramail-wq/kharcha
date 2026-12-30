from __future__ import annotations

from datetime import date

import pytest

from conftest import SAMPLES
from kharcha.merchants import merchant_name
from kharcha.statements import StatementError, parse_statement


def read(name: str, *, card: bool = False):  # type: ignore[no-untyped-def]
    return parse_statement((SAMPLES / name).read_bytes(), card=card)


def test_debit_and_credit_columns() -> None:
    result = read("savings-debit-credit.csv")
    assert len(result.rows) == 9
    assert result.rows[0].amount_paise == 78_500_00
    assert result.rows[1].amount_paise == -21_000_00
    assert result.rows[-1].date == date(2026, 6, 30)
    assert result.balance_check
    assert (result.balance_check.checked, result.balance_check.broken_places) == (8, [])


def test_summary_below_the_table_is_reported_not_imported() -> None:
    [row] = read("savings-debit-credit.csv").unreadable
    assert "STATEMENT SUMMARY" in row.text


def test_newest_first_is_turned_round_and_wrapped_text_is_joined() -> None:
    result = read("savings-tab-newest-first.tsv")
    assert [row.date.day for row in result.rows] == [3, 8, 12]
    assert result.rows[1].description.endswith("KORAMANGALA PUMP")
    assert result.balance_check and result.balance_check.broken_places == []
    assert result.unreadable == []


def test_card_purchases_are_negative_and_marked_credits_positive() -> None:
    amounts = [row.amount_paise for row in read("card-cr-suffix.csv", card=True).rows]
    assert amounts == [-486_00, -2_299_00, 1_150_00, -119_00, 3_418_00]


def test_problems_are_listed_with_line_numbers() -> None:
    result = read("messy.csv")
    assert [(row.place, row.reason.split(":")[0]) for row in result.unreadable] == [
        ("line 4", "date does not match the rest"),
        ("line 5", "no amount"),
    ]
    assert result.balance_check
    # Line 6 follows the unreadable rows, so its balance cannot follow from line 3 either.
    assert result.balance_check.broken_places == ["line 6", "line 7"]


def test_signed_amounts_and_a_marker_column() -> None:
    signed = parse_statement(b"Date,Description,Amount\n2026-01-02,TEA,-20\n2026-01-03,PAY,900\n")
    assert [r.amount_paise for r in signed.rows] == [-2000, 90000]
    marked = parse_statement(
        b"Date,Details,Amount,Dr/Cr\n2026-01-02,TEA,20,DR\n2026-01-03,PAY,900,CR\n"
    )
    assert [r.amount_paise for r in marked.rows] == [-2000, 90000]


def test_same_day_rows_use_balances_to_find_their_order() -> None:
    result = parse_statement(
        b"Date,Description,Debit,Credit,Balance\n"
        b"2026-01-02,SECOND,30,,70\n2026-01-02,FIRST,,100,100\n"
    )
    assert [r.description for r in result.rows] == ["FIRST", "SECOND"]


def test_both_sides_filled_is_not_guessed() -> None:
    result = parse_statement(
        b"Date,Description,Debit,Credit\n2026-01-02,ODD,30,40\n2026-01-03,FINE,30,\n"
    )
    assert [r.description for r in result.rows] == ["FINE"]
    assert "both" in result.unreadable[0].reason


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (b"PK\x03\x04rest", "Excel file is damaged"),
        (b"\xd0\xcf\x11\xe0rest", "Excel file is damaged"),
        (b"%PDF-1.7", "PDF is damaged"),
        (b"\xd0\xcf\x11\xe0" + "EncryptedPackage".encode("utf-16-le"), "locked"),
        (b"", "No transaction table"),
        (b"a,b,c\n1,2,3\n", "No transaction table"),
        (b"Date,Description,Amount\nsoon,TEA,20\n", "no row in it has a date"),
        (b"Date,Description,Amount\n2026-01-02,TEA,lots\n", "none of its rows"),
    ],
)
def test_unusable_files_say_what_is_wrong(data: bytes, message: str) -> None:
    with pytest.raises(StatementError, match=message):
        parse_statement(data)


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16", "cp1252"])
def test_encodings(encoding: str) -> None:
    text = "Date;Description;Amount\n02/01/2026;CAFÉ;-20\n"
    assert parse_statement(text.encode(encoding)).rows[0].description == "CAFÉ"


@pytest.mark.parametrize(
    ("narration", "name"),
    [
        ("UPI-SWIGGY-SWIGGY8@YBL-YESB0YBLUPI-412233445566-PAYMENT", "Swiggy"),
        ("UPI/412345678901/BLINKIT/okbank/UTIB", "Blinkit"),
        ("POS 416021XXXXXX8830 DMART AVENUE", "Dmart Avenue"),
        ("NEFT CR-CITI0000004-NIMBUS SOFTWARE PVT LTD-SALARY JUN 2026", "Nimbus Software"),
        ("ACH D- NETFLIX COM-SI-88213", "Netflix"),
        ("AMAZON PAY INDIA PVT LTD REFUND", "Amazon"),
        ("ATW-416021XXXXXX8830-S1ANMG21-BENGALURU", "ATM withdrawal"),
        ("IB BILLPAY DR-CREDIT CARD-XX4417", "Card payment"),
        ("INTEREST PAID TILL 30-JUN-2026", "Interest"),
        ("1234567890", "1234567890"),
    ],
)
def test_merchant_names(narration: str, name: str) -> None:
    assert merchant_name(narration) == name
