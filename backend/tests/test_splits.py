from __future__ import annotations

import csv
import io
from typing import Any

import pytest

from conftest import Api


@pytest.fixture
def bill(api: Api) -> Any:
    return api.add(api.account(), "2026-01-02", "DMART BILL", -1000)


def split(api: Api, item: Any, *parts: tuple[str, int]) -> Any:
    body = {"parts": [{"category_id": api.categories[n], "amount_paise": p} for n, p in parts]}
    return api.client.put(f"/api/transactions/{item['id']}/split", json=body)


def test_parts_count_under_their_own_categories(api: Api, bill: Any) -> None:
    response = split(api, bill, ("Groceries", -700), ("Shopping", -300))
    assert response.status_code == 200
    overview = api.client.get("/api/overview?month=2026-01").json()
    assert {c["name"]: c["spending_paise"] for c in overview["categories"]} == {
        "Groceries": 700,
        "Shopping": 300,
    }
    assert overview["total"]["spending_paise"] == 1000
    assert overview["needs_category"] == 0
    # Two parts are still one payment.
    assert [m["count"] for m in overview["merchants"]] == [1]
    for name in ("Groceries", "Shopping"):
        assert len(api.rows(category=api.categories[name])) == 1
    assert api.rows(category="none") == []


def test_parts_count_against_budgets(api: Api, bill: Any) -> None:
    split(api, bill, ("Groceries", -700), ("Shopping", -300))
    shopping = api.categories["Shopping"]
    api.client.put(f"/api/budgets/{shopping}/2026-01", json={"limit_paise": 250})
    [budget] = api.client.get("/api/budgets?month=2026-01").json()
    assert (budget["spent_paise"], budget["state"]) == (300, "over")


@pytest.mark.parametrize(
    ("parts", "message"),
    [
        ([("Groceries", -1000)], "at least two"),
        ([("Groceries", -700), ("Shopping", -200)], "₹1.00 short of"),
        ([("Groceries", -700), ("Shopping", -400)], "₹1.00 more than"),
        ([("Groceries", -1500), ("Shopping", 500)], "same direction"),
        ([("Groceries", -1000), ("Shopping", 0)], "needs an amount"),
    ],
)
def test_parts_must_make_up_the_whole(
    api: Api, bill: Any, parts: list[tuple[str, int]], message: str
) -> None:
    response = split(api, bill, *parts)
    assert response.status_code == 422
    assert message in response.json()["detail"]
    assert api.rows()[0]["splits"] == []


def test_rules_leave_a_split_alone_and_a_category_undoes_it(api: Api, bill: Any) -> None:
    split(api, bill, ("Groceries", -700), ("Shopping", -300))
    rule = {"pattern": "DMART", "category_id": api.categories["Fees"]}
    api.client.post("/api/rules", json=rule)
    assert api.rows()[0]["category_source"] == "split"
    fees = {"category_id": api.categories["Fees"]}
    api.client.patch(f"/api/transactions/{bill['id']}", json=fees)
    [row] = api.rows()
    assert (row["category"], row["splits"]) == ("Fees", [])


def test_splitting_again_replaces_the_parts(api: Api, bill: Any) -> None:
    split(api, bill, ("Groceries", -700), ("Shopping", -300))
    split(api, bill, ("Gifts", -500), ("Shopping", -500))
    [row] = api.rows()
    assert [part["amount_paise"] for part in row["splits"]] == [-500, -500]
    assert api.rows(category=api.categories["Groceries"]) == []


def test_export_has_a_row_per_part(api: Api, bill: Any) -> None:
    split(api, bill, ("Groceries", -700), ("Shopping", -300))
    text = api.client.get("/api/transactions/export").content.decode("utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(text)))
    assert [(r["Category"], r["Amount"]) for r in rows] == [
        ("Groceries", "-7.00"),
        ("Shopping", "-3.00"),
    ]


def test_one_category_counts_only_its_own_parts(api: Api, bill: Any) -> None:
    split(api, bill, ("Groceries", -700), ("Shopping", -300))
    api.add(bill["account_id"], "2026-01-03", "BIGBASKET", -50)
    groceries = {"category": api.categories["Groceries"]}
    page = api.client.get("/api/transactions", params=groceries).json()
    assert (page["total"], page["money_out_paise"], page["money_in_paise"]) == (2, 750, 0)
    text = api.client.get("/api/transactions/export", params=groceries).content.decode("utf-8-sig")
    rows = csv.DictReader(io.StringIO(text))
    assert [(r["Category"], r["Amount"]) for r in rows] == [
        ("Groceries", "-7.00"),
        ("Groceries", "-0.50"),
    ]


def test_deleting_a_category_dissolves_its_splits(api: Api, bill: Any) -> None:
    split(api, bill, ("Gifts", -700), ("Shopping", -300))
    assert api.client.delete(f"/api/categories/{api.categories['Gifts']}").status_code == 204
    [row] = api.rows()
    assert (row["splits"], row["category_source"]) == ([], "rule")


def test_splitting_a_transfer_frees_the_other_half(api: Api) -> None:
    bank, card = api.account(), api.account("Card", "card")
    api.sample(bank, "savings-debit-credit.csv")
    api.sample(card, "card-cr-suffix.csv")
    sent = next(t for t in api.rows(source="transfer") if t["amount_paise"] < 0)
    assert split(api, sent, ("Fees", -1800), ("Shopping", -340_000)).status_code == 200
    assert [row["matched"] for row in api.rows(source="transfer")] == [False]
