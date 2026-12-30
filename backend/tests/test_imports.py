from __future__ import annotations

from conftest import SAMPLES, Api


def test_preview_changes_nothing(api: Api) -> None:
    bank = api.account()
    data = (SAMPLES / "savings-debit-credit.csv").read_bytes()
    preview = api.upload(bank, data, "/api/imports/preview").json()
    assert (preview["new"], preview["duplicates"]) == (9, 0)
    assert (preview["balances_checked"], preview["balance_breaks"]) == (8, [])
    assert preview["columns"]["debit"] == "Debit Amount"
    assert api.rows() == [] and api.client.get("/api/imports").json() == []


def test_identical_purchases_are_both_kept(api: Api) -> None:
    bank = api.account()
    assert api.sample(bank, "savings-debit-credit.csv")["added"] == 9
    assert len(api.rows(q="chai point")) == 2


def test_importing_twice_adds_nothing(api: Api) -> None:
    bank = api.account()
    api.sample(bank, "savings-debit-credit.csv")
    data = (SAMPLES / "savings-debit-credit.csv").read_bytes()
    again = api.upload(bank, data)
    assert again.status_code == 422 and "already been imported" in again.json()["detail"]
    assert len(api.rows()) == 9


def test_overlapping_statements_add_only_new_rows(api: Api) -> None:
    bank = api.account(opening=23_840_50)
    api.sample(bank, "savings-debit-credit.csv")
    batch = api.sample(bank, "savings-overlap.csv")
    assert (batch["added"], batch["duplicates"]) == (2, 2)
    # The app's own total agrees with the last balance the bank printed.
    assert api.client.get("/api/accounts").json()[0]["balance_paise"] == 1_32_523_50


def test_the_same_file_can_go_into_another_account(api: Api) -> None:
    one, two = api.account("One"), api.account("Two")
    api.sample(one, "savings-debit-credit.csv")
    assert api.sample(two, "savings-debit-credit.csv")["added"] == 9


def test_a_third_identical_purchase_is_new(api: Api) -> None:
    bank = api.account()
    header = b"Date,Description,Amount\n"
    api.upload(bank, header + b"2026-01-02,TEA,-20\n" * 2)
    result = api.upload(bank, header + b"2026-01-02,TEA,-20\n" * 3).json()
    assert (result["added"], result["duplicates"]) == (1, 2)


HEAD = "Date,Narration,Debit,Credit,Balance\n"


def test_the_same_month_in_another_format_adds_nothing(api: Api) -> None:
    """Many banks shorten the narration in one format and not in another."""
    bank = api.account()
    rows = ["01/06/2026,{},20,,980", "01/06/2026,{},20,,960", "02/06/2026,{},,50,1010"]
    names = ["UPI-CHAI POINT-chai@okbank-412345678901", "UPI-METRO-m@okbank-412345678902", "RAVI"]
    long = HEAD + "\n".join(r.format(n) for r, n in zip(rows, names, strict=True))
    short = HEAD + "\n".join(r.format(n[:6]) for r, n in zip(rows, names, strict=True))
    assert api.upload(bank, long.encode()).json()["added"] == 3
    # A payment of the same size that day has another balance, so it is another payment.
    later = f"{short}\n02/06/2026,UPI-CH,20,,990\n"
    batch = api.upload(bank, later.encode()).json()
    assert (batch["added"], batch["duplicates"]) == (1, 3)


def test_a_card_statement_worded_differently_adds_nothing(api: Api) -> None:
    """Cards print no balance to compare, so the payee has to agree."""
    card = api.account("Card", "card")
    head = "Date,Details,Amount (INR)\n"
    first = head + "01 Jun 2026,SWIGGY BANGALORE IN,450.00\n01 Jun 2026,UBER TRIP,450.00\n"
    again = head + (
        "01 Jun 2026,TRIP ADVISOR,450.00\n"
        "01 Jun 2026,UBER 8005928996 TRIP 9912,450.00\n"
        "01 Jun 2026,SWIGGY BANGALORE IND 12 PTS,450.00\n"
        "01 Jun 2026,SWIGGY BANGALORE IND 9 PTS,450.00\n"
        "01 Jun 2026,THIRD WAVE COFFEE,450.00\n"
    )
    api.upload(card, first.encode())
    preview = api.upload(card, again.encode(), "/api/imports/preview").json()
    # The trip agrees best with the other trip, although both have a word in common with it.
    assert [row["duplicate"] for row in preview["rows"]] == [False, True, True, False, False]


def test_what_was_typed_by_hand_is_recognised_on_the_statement(api: Api) -> None:
    bank = api.account(opening=1000_00)
    api.add(bank, "2026-06-01", "Swiggy", -450_00, "Gifts")
    text = (
        HEAD + "01/06/2026,UPI-SWIGGY-swiggy@okbank-412345678901,450,,550\n02/06/2026,TEA,20,,530\n"
    )
    assert api.upload(bank, text.encode()).json()["added"] == 1
    assert [row["category"] for row in api.rows(q="swiggy")] == ["Gifts"]
    [account] = api.client.get("/api/accounts").json()
    assert (account["balance_paise"], account["check"]["gaps"]) == (530_00, [])


def test_cash_put_in_the_wallet_by_hand_is_not_income(api: Api) -> None:
    bank, wallet = api.account(), api.account("Wallet", "cash")
    api.upload(bank, b"Date,Narration,Debit,Credit\n01/06/2026,ATW-4160XX-MG ROAD,2000,\n")
    assert api.add(wallet, "2026-06-01", "From the ATM", 2000_00)["category_source"] == "transfer"
    total = api.client.get("/api/overview?month=2026-06").json()["total"]
    assert (total["income_paise"], total["spending_paise"]) == (0, 0)


def test_a_bill_called_a_transfer_still_finds_its_other_half(api: Api) -> None:
    """The card's statement comes later, and its side of the payment is no more income than ours."""
    bank, card = api.account(), api.account("Card", "card")
    paid = api.add(bank, "2026-01-08", "BILLPAY CREDIT CARD", -900_00, "Investments")
    text = b"Date,Details,Amount\n09/01/2026,PAYMENT RECEIVED THANK YOU,900 Cr\n10/01/2026,TEA,20\n"
    api.upload(card, text)
    total = api.client.get("/api/overview?month=2026-01").json()["total"]
    assert (total["income_paise"], total["spending_paise"]) == (0, 20_00)
    # What the person chose is left as it was, also when the other half goes away again.
    [batch] = api.client.get("/api/imports").json()
    assert api.rows(account_id=bank)[0]["category"] == "Investments"
    api.client.delete(f"/api/imports/{batch['id']}")
    assert [(r["id"], r["category"]) for r in api.rows()] == [(paid["id"], "Investments")]


def test_card_payment_is_matched_and_not_counted(api: Api) -> None:
    bank, card = api.account(), api.account("Card", "card")
    api.sample(bank, "savings-debit-credit.csv")
    api.sample(card, "card-cr-suffix.csv")
    transfers = api.rows(source="transfer")
    assert sorted(t["amount_paise"] for t in transfers) == [-3_418_00, 3_418_00]
    total = api.client.get("/api/overview", params={"month": "2026-06"}).json()["total"]
    assert total["income_paise"] == 79_012_00
    bank_spend = 21_000_00 + 642_00 + 120_00 + 649_00 + 2_000_00
    card_spend = 486_00 + 2_299_00 - 1_150_00 + 119_00
    assert total["spending_paise"] == bank_spend + card_spend


def test_undo_removes_rows_and_unpairs_transfers(api: Api) -> None:
    bank, card = api.account(), api.account("Card", "card")
    api.sample(bank, "savings-debit-credit.csv")
    batch = api.sample(card, "card-cr-suffix.csv")
    assert api.client.delete(f"/api/imports/{batch['id']}").json() == {"removed": 5}
    assert api.rows(source="transfer") == []
    assert len(api.rows()) == 9
    assert api.sample(card, "card-cr-suffix.csv")["added"] == 5
    assert len(api.rows(source="transfer")) == 2


def test_equal_amounts_without_a_hint_are_left_alone(api: Api) -> None:
    one, two = api.account("One"), api.account("Two")
    api.upload(one, b"Date,Description,Amount\n2026-01-02,SHOES,-500\n")
    api.upload(two, b"Date,Description,Amount\n2026-01-02,FROM RAVI,500\n")
    assert api.rows(source="transfer") == []


def test_calling_a_transfer_something_else_frees_both_halves(api: Api) -> None:
    bank, card = api.account(), api.account("Card", "card")
    api.sample(bank, "savings-debit-credit.csv")
    api.sample(card, "card-cr-suffix.csv")
    sent = next(t for t in api.rows(source="transfer") if t["amount_paise"] < 0)
    api.client.patch(
        f"/api/transactions/{sent['id']}", json={"category_id": api.categories["Fees"]}
    )
    [card_side] = api.rows(source="transfer")
    assert (card_side["amount_paise"], card_side["matched"]) == (3_418_00, False)


def test_upload_errors(api: Api) -> None:
    bank = api.account()
    assert api.upload(bank, b"%PDF-1.7").status_code == 422
    assert api.upload(bank, b"x" * (5 * 1024 * 1024 + 1)).status_code == 413
    assert api.upload(999, b"Date,Description,Amount\n2026-01-02,TEA,-20\n").status_code == 404
    assert api.client.delete("/api/imports/99").status_code == 404
