"""Money between the person's own accounts, which is neither spent nor earned.

That has to hold after any change, and while only one of the two statements is here.
"""

from __future__ import annotations

from conftest import Api


def total(api: Api, month: str) -> tuple[int, int]:
    found = api.client.get(f"/api/overview?month={month}").json()["total"]
    return found["income_paise"] // 100, found["spending_paise"] // 100


def test_no_change_leaves_half_a_transfer_behind(api: Api) -> None:
    bank, card = api.account(), api.account("Card", "card")
    paid = api.add(bank, "2026-01-08", "CREDIT CARD BILL", -900_00)
    api.add(card, "2026-01-09", "PAYMENT RECEIVED THANK YOU", 900_00)
    api.add(card, "2026-01-20", "SHOP", -10_00)
    assert total(api, "2026-01") == (0, 10)
    # A slip of the hand, put right again.
    path = f"/api/transactions/{paid['id']}"
    for name, spent in (("Fees", 910), ("Transfers", 10)):
        api.client.patch(path, json={"category_id": api.categories[name]})
        assert total(api, "2026-01") == (0, spent)
    # The same payment twice, and then the one that was matched is deleted.
    api.add(bank, "2026-01-08", "CREDIT CARD BILL", -900_00)
    assert total(api, "2026-01") == (0, 910)
    api.client.delete(path)
    assert total(api, "2026-01") == (0, 10)


def test_a_corrected_kind_completes_the_pair(api: Api) -> None:
    bank, card = api.account(), api.account("Card", "bank")
    own = api.client.post("/api/categories", json={"name": "Card bills", "kind": "expense"}).json()
    paid = api.add(bank, "2026-01-08", "CREDIT CARD BILL", -900_00)
    api.client.patch(f"/api/transactions/{paid['id']}", json={"category_id": own["id"]})
    api.add(card, "2026-01-09", "PAYMENT RECEIVED THANK YOU", 900_00)
    assert total(api, "2026-01") == (900, 900)
    api.client.put(f"/api/categories/{own['id']}", json={"name": "Card bills", "kind": "transfer"})
    assert total(api, "2026-01") == (900, 0)
    api.client.put(f"/api/accounts/{card}", json={"name": "Card", "kind": "card"})
    assert total(api, "2026-01") == (0, 0)
    assert all(row["matched"] for row in api.rows())


def test_cash_called_a_transfer_by_hand_is_matched_too(api: Api) -> None:
    bank, wallet = api.account(), api.account("Wallet", "cash")
    api.add(bank, "2026-06-01", "ATW-4160XX-MG ROAD", -2000_00)
    api.add(wallet, "2026-06-01", "From the ATM", 2000_00, "Transfers")
    assert total(api, "2026-06") == (0, 0)


def test_transfers_need_no_category_of_their_own(api: Api) -> None:
    for name in ("Transfers", "Investments"):
        path = f"/api/categories/{api.categories[name]}"
        assert api.client.put(path, json={"name": name, "kind": "expense"}).status_code == 200
    bank, wallet = api.account(), api.account("Wallet", "cash")
    api.add(bank, "2026-06-01", "ATM CASH", -500_00)
    assert api.add(wallet, "2026-06-01", "ATM CASH", 500_00)["category"] == "Transfers 2"


def test_a_card_on_its_own_has_no_income(api: Api) -> None:
    card = api.account("Card", "card")
    api.add(card, "2026-06-02", "SWIGGY BANGALORE", -450_00)
    paid = api.add(card, "2026-06-05", "PAYMENT RECEIVED - THANK YOU", 12_000_00)
    assert (paid["category"], paid["matched"]) == ("Transfers", False)
    # These two could be either, so the person decides. Neither is income in the meantime.
    for text in ("TELE TRANSFER CREDIT", "REFUND OF PAYMENT TO MAYA STORES"):
        assert api.add(card, "2026-06-06", text, 500_00)["category"] is None
    assert total(api, "2026-06") == (0, 450)


def test_a_card_bill_is_not_spending_while_the_card_has_yet_to_say_so(api: Api) -> None:
    bank, card = api.account(), api.account("Card", "card")
    api.add(card, "2026-06-20", "SHOP", -100_00)
    bill = api.add(bank, "2026-06-25", "BILLPAY-CREDIT CARD-XX4417", -900_00)
    assert (bill["category"], bill["matched"]) == ("Transfers", False)
    assert total(api, "2026-06") == (0, 100)
    assert api.add(card, "2026-06-26", "PAYMENT RECEIVED", 900_00)["matched"]


def test_a_bill_of_a_card_that_is_not_on_record_is_spending(api: Api) -> None:
    bank, card = api.account(), api.account("Card", "card")
    api.add(bank, "2026-06-25", "BILLPAY-CREDIT CARD-XX4417", -900_00)
    assert total(api, "2026-06") == (0, 900)
    # Now the card is on record, but not up to that day. And then well past it.
    for day, spent in (("2026-06-20", 10), ("2026-07-01", 910)):
        api.add(card, day, "SHOP", -10_00)
        assert total(api, "2026-06") == (0, spent)


def test_a_payee_that_was_another_account_before_is_one_again(api: Api) -> None:
    salary, daily = api.account("Salary"), api.account("Daily")
    api.add(salary, "2026-06-02", "NEFT-MEERA K-612345678901", -30_000_00)
    assert total(api, "2026-06") == (0, 30_000)
    api.add(daily, "2026-06-02", "NEFT-612345678901-SALARY AC", 30_000_00)
    assert total(api, "2026-06") == (0, 0)
    # A month later, only one of the two statements is here.
    again = api.add(salary, "2026-07-02", "NEFT-MEERA K-698765432109", -30_000_00)
    assert (again["category"], again["matched"]) == ("Transfers", False)
    assert total(api, "2026-07") == (0, 0)
    # The other one arrives without the money in it, so this time it went elsewhere.
    api.add(daily, "2026-07-20", "SHOP", -10_00)
    assert total(api, "2026-07") == (0, 30_010)
