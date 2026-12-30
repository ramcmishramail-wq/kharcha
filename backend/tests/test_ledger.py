from __future__ import annotations

import csv
import io

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from fastapi.testclient import TestClient

from conftest import Api
from kharcha.cli import main
from kharcha.models import Base


def test_migrations_match_the_models(client: TestClient) -> None:
    engine = client.app.state.engine  # type: ignore[attr-defined]
    with engine.connect() as connection:
        assert compare_metadata(MigrationContext.configure(connection), Base.metadata) == []


def test_filters_and_totals(api: Api) -> None:
    bank, cash = api.account(), api.account("Wallet", "cash")
    api.add(bank, "2026-01-31", "SWIGGY", -300)
    api.add(bank, "2026-02-01", "MYSTERY 100%", -200)
    api.add(cash, "2026-02-02", "FROM RAVI", 900)
    page = api.client.get("/api/transactions", params={"month": "2026-02"}).json()
    assert (page["total"], page["money_in_paise"], page["money_out_paise"]) == (2, 900, 200)
    assert len(api.rows(account_id=cash)) == 1
    assert len(api.rows(category="none")) == 2
    assert len(api.rows(category=api.categories["Eating out"])) == 1
    assert len(api.rows(start="2026-02-01", end="2026-02-01")) == 1
    # A percent sign is something to look for, not a wildcard.
    assert [r["description"] for r in api.rows(q="%")] == ["MYSTERY 100%"]
    assert [r["amount_paise"] for r in api.rows(sort="largest")] == [900, -300, -200]
    page = api.client.get("/api/transactions", params={"limit": 1, "offset": 1}).json()
    assert (len(page["items"]), page["total"]) == (1, 3)
    assert api.client.get("/api/transactions?category=abc").status_code == 422


def test_export_disarms_formulas(api: Api) -> None:
    api.add(api.account(), "2026-01-02", "=HYPERLINK(1)", -12345)
    text = api.client.get("/api/transactions/export").content.decode("utf-8-sig")
    [row] = csv.DictReader(io.StringIO(text))
    assert (row["Description"], row["Amount"]) == ("'=HYPERLINK(1)", "-123.45")


def test_notes_and_bulk_changes(api: Api) -> None:
    bank = api.account()
    ids = [api.add(bank, "2026-01-02", f"ITEM {n}", -100)["id"] for n in range(3)]
    api.client.patch(f"/api/transactions/{ids[0]}", json={"note": " birthday "})
    assert [r["description"] for r in api.rows(q="birthday")] == ["ITEM 0"]
    body = {"ids": ids[:2], "category_id": api.categories["Gifts"]}
    assert api.client.post("/api/transactions/categorise", json=body).json()["updated"] == 2
    assert len(api.rows(category=api.categories["Gifts"], source="manual")) == 2
    assert api.client.delete(f"/api/transactions/{ids[0]}").status_code == 204
    assert api.client.delete(f"/api/transactions/{ids[0]}").status_code == 404


def test_manual_duplicates_are_allowed(api: Api) -> None:
    bank = api.account()
    for _ in range(2):
        api.add(bank, "2026-01-02", "TEA", -100)
    assert len(api.rows()) == 2


def test_accounts(api: Api) -> None:
    bank = api.account(opening=5000)
    clash = api.client.post("/api/accounts", json={"name": "bank"})
    assert clash.status_code == 422 and "already one called" in clash.json()["detail"]
    api.add(bank, "2026-01-02", "TEA", -100)
    body = {"name": "Main", "kind": "bank", "opening_paise": 100}
    assert api.client.put(f"/api/accounts/{bank}", json=body).json()["balance_paise"] == 0
    assert api.client.delete(f"/api/accounts/{bank}").status_code == 204
    assert api.rows() == [] and api.client.get("/api/accounts").json() == []


def test_deleting_a_category_frees_its_transactions(api: Api) -> None:
    added = api.client.post("/api/categories", json={"name": "Pets"}).json()
    row = api.add(api.account(), "2026-01-02", "VET", -100)
    api.client.patch(f"/api/transactions/{row['id']}", json={"category_id": added["id"]})
    api.client.put(f"/api/budgets/{added['id']}/2026-01", json={"limit_paise": 100})
    renamed = api.client.put(f"/api/categories/{added['id']}", json={"name": "Animals"})
    assert renamed.json()["name"] == "Animals"
    assert api.client.delete(f"/api/categories/{added['id']}").status_code == 204
    assert api.rows()[0]["category_source"] == "none"
    assert api.client.get("/api/budgets?month=2026-01").json() == []


def test_other_websites_cannot_write_or_reach_in(client: TestClient) -> None:
    body = {"name": "X"}
    evil = client.post("/api/accounts", json=body, headers={"Origin": "https://evil.example"})
    assert evil.status_code == 403
    same = client.post("/api/accounts", json=body, headers={"Origin": "http://localhost"})
    assert same.status_code == 201
    assert client.get("/api/accounts", headers={"Host": "evil.example"}).status_code == 400


def test_a_failed_request_saves_nothing(api: Api) -> None:
    bad = {"account_id": api.account(), "date": "2026-01-02", "description": "X",
           "amount_paise": 0}  # fmt: skip
    assert api.client.post("/api/transactions", json=bad).status_code == 422
    assert api.rows() == []
    assert api.client.get("/api/nothing").status_code == 404


def test_command_line_demo(tmp_path, capsys) -> None:  # type: ignore[no-untyped-def]
    path = str(tmp_path / "new" / "demo.db")
    assert main(["demo", "--db", path]) == 0
    assert main(["demo", "--db", path]) == 1
    assert "already has accounts" in capsys.readouterr().err
