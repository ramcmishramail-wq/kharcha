"""Mistakes the app used to make, and the ways to put a misread file right."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from sqlalchemy.orm import Session

from conftest import Api
from kharcha.categorise import contains_word
from kharcha.db import alembic_config, make_engine, migrate
from kharcha.merchants import merchant_name
from kharcha.models import ImportBatch
from kharcha.money import parse_amount
from kharcha.statements import parse_statement


@pytest.mark.parametrize(
    ("text", "amount"),
    [
        ("500.00Cr", (500_00, "CR")),
        ("INR1200", (1200_00, None)),
        ("Rs.500.00 D", (500_00, "DR")),
        ("Cr500", (500_00, "CR")),
    ],
)
def test_amounts_with_no_space(text: str, amount: tuple[int, str | None]) -> None:
    assert parse_amount(text) == amount


@pytest.mark.parametrize(
    ("pattern", "text", "found"),
    [
        ("JIO", "UPI-AJIO-ajio@ybl", False),
        ("JIO", "UPI-AJIO-JIO PREPAID", True),
        ("RENT", "TORRENT POWER", False),
        ("CHARGES", "MOBILE RECHARGES", False),
        ("AMAZON", "UPI/AMAZONPAY", True),
        ("SHELL", "POS4166SHELL", True),
        ("-SHOP", "UPI-SHOP", True),
    ],
)
def test_rules_look_at_the_start_of_words(pattern: str, text: str, found: bool) -> None:
    assert contains_word(text, pattern) is found


def test_names_behind_unusual_prefixes() -> None:
    assert merchant_name("VIN/AMAZON/20260101/612345") == "Amazon"
    assert merchant_name("BIL/ONL/000123/BESCOM") == "Bescom"
    assert merchant_name("NEFT-STATE BANK OF INDIA") == "State Bank of India"


def sources(api: Api) -> set[str]:
    items = api.client.get("/api/transactions").json()["items"]
    return {item["category_source"] for item in items}


@pytest.mark.parametrize(
    ("sent", "got", "kind", "matched"),
    [
        # Rent paid to a landlord and an unrelated payment of the same size.
        ("NEFT TRANSFER TO LANDLORD", "UPI-FRIEND-DINNER", "bank", False),
        ("ATM WDL MG ROAD", "UPI-FRIEND-DINNER", "bank", False),
        ("IMPS-SELF-SAVINGS", "IMPS CREDIT", "bank", True),
        ("NEFT TRANSFER TO 2", "NEFT TRANSFER FROM 1", "bank", True),
        ("IMPS-612345678901-RAVI", "IMPS/612345678901/RAVI", "bank", True),
        ("ATM WDL MG ROAD", "OPENING", "cash", True),
        ("BILLDESK HDFC", "PAYMENT RECEIVED", "card", True),
        ("SHOP PURCHASE", "SHOP REVERSAL", "card", False),
    ],
)
def test_transfers_need_evidence(api: Api, sent: str, got: str, kind: str, matched: bool) -> None:
    one, two = api.account("One"), api.account("Two", kind)
    head = "Date,Narration,Withdrawal,Deposit\n"
    api.upload(one, f"{head}10/04/2026,{sent},5000,\n".encode())
    api.upload(two, f"{head}11/04/2026,{got},,5000\n".encode())
    assert (sources(api) == {"transfer"}) is matched


def test_a_deposit_well_before_the_payment_is_not_its_other_half(api: Api) -> None:
    one, two = api.account("One"), api.account("Two")
    head = "Date,Narration,Withdrawal,Deposit\n"
    api.upload(one, f"{head}10/04/2026,TO SELF,5000,\n".encode())
    api.upload(two, f"{head}06/04/2026,FROM SELF,,5000\n".encode())
    assert "transfer" not in sources(api)


AMBIGUOUS = b"Date,Narration,Amount\n03/04/2026,SHOP,100\n05/04/2026,SHOP,200\n"
NEXT_MONTH = b"Date,Narration,Amount\n04/02/2026,SHOP,300\n04/09/2026,SHOP,400\n"
FINE = b"Date,Narration,Debit,Credit\n03/05/2026,SHOP,300,\n04/05/2026,PAY,,400\n"


def send(api: Api, account: int, data: bytes, path: str = "/preview", **fields: str) -> Any:
    reply = api.client.post(
        f"/api/imports{path}",
        data={"account_id": account, **fields},
        files={"file": ("a.csv", data)},
    )
    assert reply.status_code in (200, 201), reply.text
    return reply.json()


def read(preview: Any) -> list[tuple[str, int]]:
    return [(row["date"], row["amount_paise"]) for row in preview["rows"]]


def test_the_person_can_correct_dates_and_direction(api: Api) -> None:
    account = api.account()
    first = send(api, account, AMBIGUOUS)
    assert (first["either_order"], first["date_is_guess"], first["date_order"]) == (
        True,
        True,
        "day",
    )
    assert read(first) == [("2026-04-03", 100_00), ("2026-04-05", 200_00)]

    fixed = send(api, account, AMBIGUOUS, order="month", swap="true")
    assert (fixed["either_order"], fixed["date_is_guess"], fixed["date_order"]) == (
        True,
        False,
        "month",
    )
    assert fixed["swapped"] is True
    assert read(fixed) == [("2026-03-04", -100_00), ("2026-05-04", -200_00)]
    send(api, account, AMBIGUOUS, "", order="month", swap="true")
    items = api.client.get("/api/transactions").json()["items"]
    assert sorted((i["date"], i["amount_paise"]) for i in items) == read(fixed)


def test_a_correction_is_remembered_for_the_same_kind_of_file(api: Api) -> None:
    account, other = api.account(), api.account("Other")
    send(api, account, AMBIGUOUS, "", order="month", swap="true")

    again = send(api, account, NEXT_MONTH)
    assert read(again) == [("2026-04-02", -300_00), ("2026-04-09", -400_00)]
    assert (again["date_is_guess"], again["swapped"]) == (False, True)
    # It can still be overruled, and then the newest choice is the one that lasts.
    assert read(send(api, account, NEXT_MONTH, order="day", swap="false")) == [
        ("2026-02-04", 300_00),
        ("2026-09-04", 400_00),
    ]

    # A file with other columns, or for another account, starts afresh.
    assert read(send(api, account, FINE)) == [("2026-05-03", -300_00), ("2026-05-04", 400_00)]
    assert send(api, other, NEXT_MONTH)["date_is_guess"] is True

    # Undoing the import forgets it.
    batch = api.client.get("/api/imports").json()[0]["id"]
    api.client.delete(f"/api/imports/{batch}")
    assert send(api, account, NEXT_MONTH)["date_is_guess"] is True


def test_an_earlier_file_that_was_certain_settles_a_later_one(api: Api) -> None:
    account = api.account()
    send(api, account, b"Date,Narration,Amount\n25/04/2026,SHOP,100\n", "")
    preview = send(api, account, AMBIGUOUS)
    assert (preview["date_is_guess"], preview["date_order"]) == (False, "day")


def test_month_first_is_ignored_where_it_cannot_be_right() -> None:
    result = parse_statement(b"Date,Narration,Amount\n23/04/2026,SHOP,100\n", order="month")
    assert (result.rows[0].date, result.either_order) == (date(2026, 4, 23), False)


def test_balances_settle_the_direction() -> None:
    rows = b"01/04/2026,A,100,900\n02/04/2026,B,50,850\n03/04/2026,C,25,825\n"
    result = parse_statement(b"Date,Narration,Amount,Balance\n" + rows)
    assert [row.amount_paise for row in result.rows] == [-100_00, -50_00, -25_00]
    assert result.balance_check and result.balance_check.broken_places == []


@pytest.mark.parametrize(
    "text",
    [
        "Date,Details,Debit,Credit,Balance\n1/4/26,SHOP,100,,1100\n2/4/26,CAFE,50,,1150\n"
        "3/4/26,PAYMENT RECEIVED,,1000,150\n",
        "Date,Details,Amount,Balance\n1/4/26,SHOP,100,1100\n2/4/26,CAFE,50,1150\n"
        "3/4/26,PAYMENT RECEIVED,1000 Cr,150\n",
        "Date,Details,Amount,Balance\n1/4/26,SHOP,100,1100\n2/4/26,CAFE,50,1150\n"
        "3/4/26,PAYMENT RECEIVED,-1000,150\n",
    ],
)
def test_a_card_that_prints_what_is_owed(text: str) -> None:
    """The balance goes up with each purchase. That must not turn purchases into income."""
    result = parse_statement(text.encode(), card=True)
    assert [row.amount_paise for row in result.rows] == [-100_00, -50_00, 1000_00]
    assert [row.balance_paise for row in result.rows] == [-1100_00, -1150_00, -150_00]
    assert result.balance_check and result.balance_check.broken_places == []


def test_an_overdraft_that_prints_what_is_owed() -> None:
    text = b"Date,Narration,Debit,Credit,Balance\n1/4/26,A,100,,1100\n2/4/26,B,,300,800\n"
    result = parse_statement(text)
    assert [(r.amount_paise, r.balance_paise) for r in result.rows] == [
        (-100_00, -1100_00),
        (300_00, -800_00),
    ]


def test_a_card_where_only_purchases_are_marked() -> None:
    text = b"Date,Details,Amount\n1/4/26,SHOP,100 Dr\n2/4/26,PAYMENT RECEIVED,900\n"
    amounts = [row.amount_paise for row in parse_statement(text, card=True).rows]
    assert amounts == [-100_00, 900_00]


def test_a_database_from_the_first_version_is_brought_up_to_date(tmp_path: Path) -> None:
    path = tmp_path / "old.db"
    engine = make_engine(f"sqlite:///{path}")
    command.upgrade(alembic_config(engine), "0001")
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "INSERT INTO accounts (id, name, kind, opening_paise) VALUES (1, 'Bank', 'bank', 0)"
        )
        connection.exec_driver_sql(
            "INSERT INTO imports (id, account_id, filename, created_at, added, duplicates, "
            "unreadable) VALUES (1, 1, 'old.csv', '2026-01-01 00:00:00', 3, 0, 0)"
        )
    migrate(engine)
    with Session(engine) as session:
        batch = session.get_one(ImportBatch, 1)
        assert (batch.filename, batch.layout, batch.date_order, batch.swapped) == (
            "old.csv",
            "",
            None,
            False,
        )
    engine.dispose()
