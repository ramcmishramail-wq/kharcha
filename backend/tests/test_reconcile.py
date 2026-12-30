from __future__ import annotations

from typing import Any

from conftest import Api

HEAD = "Date,Narration,Withdrawal,Deposit,Balance\n"
APRIL = HEAD + "01/04/2026,SALARY,,1000,6000\n30/04/2026,RENT,400,,5600\n"
MAY = HEAD + "02/05/2026,SHOP,100,,5500\n31/05/2026,SHOP,50,,5450\n"
JUNE = HEAD + "03/06/2026,SHOP,50,,5400\n"


def check(api: Api, account: int) -> Any:
    found = next(a for a in api.client.get("/api/accounts").json() if a["id"] == account)["check"]
    assert found
    return found


def load(api: Api, account: int, *texts: str) -> None:
    for text in texts:
        assert api.upload(account, text.encode()).status_code == 201


def test_matching_statements(api: Api) -> None:
    account = api.account(opening=5000_00)
    load(api, account, MAY, APRIL, JUNE)
    assert check(api, account) == {
        "as_of": "2026-06-03",
        "stated_paise": 5400_00,
        "ledger_paise": 5400_00,
        "opening_paise": 5000_00,
        "gaps": [],
    }


def test_a_missing_statement_and_a_wrong_opening_balance(api: Api) -> None:
    account = api.account()
    load(api, account, APRIL, JUNE)
    found = check(api, account)
    assert (found["opening_paise"], found["stated_paise"], found["ledger_paise"]) == (
        5000_00,
        5400_00,
        550_00,
    )
    gap = {"kind": "missing", "after": "2026-04-30", "before": "2026-06-03"}
    assert found["gaps"] == [{**gap, "amount_paise": -150_00}]
    # Typing in part of it leaves the rest to find.
    api.add(account, "2026-05-10", "SHOP", -100_00)
    assert check(api, account)["gaps"] == [{**gap, "amount_paise": -50_00}]
    # The day of the next statement is as good a date as any day in between.
    api.add(account, "2026-06-03", "SHOP", -50_00)
    assert check(api, account)["gaps"] == []


def test_something_typed_by_hand_and_then_imported_too(api: Api) -> None:
    account = api.account(opening=5000_00)
    api.add(account, "2026-05-02", "New shoes", -100_00)
    load(api, account, APRIL, MAY)
    assert check(api, account)["gaps"] == [
        {
            "kind": "extra",
            "after": "2026-05-02",
            "before": "2026-05-31",
            "amount_paise": -100_00,
        }
    ]


def test_entries_after_the_last_statement_wait_for_the_next(api: Api) -> None:
    account = api.account(opening=5000_00)
    load(api, account, APRIL)
    api.add(account, "2026-05-02", "SHOP", -100_00)
    found = check(api, account)
    assert (found["as_of"], found["ledger_paise"], found["gaps"]) == ("2026-04-30", 5600_00, [])


def test_one_day_spread_over_two_files_imported_backwards(api: Api) -> None:
    account = api.account(opening=100_00)
    load(
        api,
        account,
        HEAD + "01/04/2026,C,30,,40\n01/04/2026,D,5,,35\n",
        HEAD + "01/04/2026,A,10,,90\n01/04/2026,B,20,,70\n",
    )
    found = check(api, account)
    assert (found["stated_paise"], found["opening_paise"], found["gaps"]) == (35_00, 100_00, [])


def test_accounts_without_printed_balances_are_not_checked(api: Api) -> None:
    account, card = api.account(), api.account("Card", "card")
    api.add(account, "2026-05-10", "SHOP", -150_00)
    load(api, card, APRIL)
    assert [a["check"] for a in api.client.get("/api/accounts").json()] == [None, None]
