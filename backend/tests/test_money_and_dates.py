from __future__ import annotations

from datetime import date

import pytest

from kharcha.money import AmountError, format_inr, parse_amount, to_plain
from kharcha.months import add_months, last_day, month_range, shift
from kharcha.statements.dates import choose_format, parse_date


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1,23,456.78", (12345678, None)),
        ("₹ 500", (50000, None)),
        ("Rs. 1,200.5", (120050, None)),
        ("INR 75.00", (7500, None)),
        ("(250.00)", (-25000, None)),
        ("-12.5", (-1250, None)),
        ("−40", (-4000, None)),
        ("99.00-", (-9900, None)),
        ("500.00 Cr", (50000, "CR")),
        ("500.00 (Dr.)", (50000, "DR")),
        ("Dr 1,000.00", (100000, "DR")),
        ("0.10", (10, None)),
        ("12.500", (1250, None)),
        ("", None),
        (" - ", None),
    ],
)
def test_parse_amount(text: str, expected: tuple[int, str | None] | None) -> None:
    assert parse_amount(text) == expected


@pytest.mark.parametrize("text", ["abc", "12.345", "1.2.3", "12 apples", "--5", "1e5", "."])
def test_parse_amount_refuses_to_guess(text: str) -> None:
    with pytest.raises(AmountError):
        parse_amount(text)


@pytest.mark.parametrize(
    ("paise", "text"),
    [
        (0, "₹0.00"),
        (99999, "₹999.99"),
        (100000, "₹1,000.00"),
        (12345678, "₹1,23,456.78"),
        (-1234567890, "-₹1,23,45,678.90"),
    ],
)
def test_indian_grouping(paise: int, text: str) -> None:
    assert format_inr(paise) == text


def test_plain_amount_keeps_the_sign_below_one_rupee() -> None:
    assert to_plain(-5) == "-0.05"
    assert to_plain(123456) == "1234.56"


def test_one_unambiguous_row_settles_the_file() -> None:
    assert choose_format(["03/04/2026", "25/04/2026"]) == ("%d/%m/%Y", False)
    assert choose_format(["03/04/2026", "04/25/2026"]) == ("%m/%d/%Y", False)


def test_ambiguous_files_are_day_first_and_flagged() -> None:
    assert choose_format(["03/04/2026", "05/06/2026"]) == ("%d/%m/%Y", True)


@pytest.mark.parametrize(
    "text", ["05/04/26", "05-Apr-2026", "05 April 2026", "2026-04-05", "05/04/2026 14:32:10"]
)
def test_common_date_styles(text: str) -> None:
    chosen = choose_format([text])
    assert chosen
    assert parse_date(text, chosen[0]) == date(2026, 4, 5)


def test_no_dates() -> None:
    assert choose_format(["hello", "31/02/2026"]) is None


def test_months() -> None:
    assert shift("2026-01", -1) == "2025-12"
    assert shift("2026-11", 14) == "2028-01"
    assert last_day("2028-02") == date(2028, 2, 29)
    assert list(month_range("2025-11", "2026-02")) == ["2025-11", "2025-12", "2026-01", "2026-02"]
    assert add_months(date(2026, 1, 31), 1) == date(2026, 2, 28)
