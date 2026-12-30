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
    assert api.rows(source="transfer") == []


def test_upload_errors(api: Api) -> None:
    bank = api.account()
    assert api.upload(bank, b"%PDF-1.7").status_code == 422
    assert api.upload(bank, b"x" * (5 * 1024 * 1024 + 1)).status_code == 413
    assert api.upload(999, b"Date,Description,Amount\n2026-01-02,TEA,-20\n").status_code == 404
    assert api.client.delete("/api/imports/99").status_code == 404
