from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from conftest import Api
from kharcha.cli import main
from kharcha.models import Account, Goal, GoalEntry, Holding, Transaction, Valuation
from kharcha.services.wealth import forecast, goal_status, net_worth, usual_left_over


def account(
    session: Session, name: str, opening: int, *moves: tuple[str, int], kind: str = "bank"
) -> None:
    row = Account(name=name, kind=kind, opening_paise=opening)
    session.add(row)
    session.flush()
    for index, (day, paise) in enumerate(moves):
        session.add(
            Transaction(account_id=row.id, date=date.fromisoformat(day), description="X",
                        merchant=f"{name} {index}", amount_paise=paise, fingerprint=str(index))
        )  # fmt: skip
    session.flush()


def test_net_worth_adds_accounts_and_holdings(session: Session) -> None:
    account(session, "Bank", 1000, ("2026-01-10", 500), ("2026-03-05", -200))
    account(session, "Card", 0, ("2026-02-10", -300))
    session.add(
        Holding(name="Loan", kind="debt", values=[
            Valuation(date=date(2026, 2, 1), value_paise=900),
            Valuation(date=date(2026, 3, 31), value_paise=800),
        ])
    )  # fmt: skip
    session.flush()
    series = net_worth(session, "2026-03", 4, date(2026, 6, 1))
    assert [(m.month, m.owned_paise, m.owed_paise) for m in series] == [
        ("2025-12", 0, 0),
        ("2026-01", 1500, 0),
        ("2026-02", 1500, 1200),
        ("2026-03", 1300, 1100),
    ]
    assert series[-1].net_paise == 200


def test_net_worth_window_does_not_change_the_answer(session: Session) -> None:
    account(session, "Bank", 1000, ("2025-01-10", 500), ("2026-03-05", -200))
    today = date(2026, 3, 31)
    assert net_worth(session, "2026-03", 1, today) == net_worth(session, "2026-03", 24, today)[-1:]


TODAY = date(2026, 1, 15)


@pytest.mark.parametrize(
    ("due", "saved", "state", "months", "monthly"),
    [
        # Today and the 15th of the next two months.
        (date(2026, 4, 1), 0, "saving", 3, 334_00),
        # The same with today's payment made, so two are left.
        (date(2026, 4, 1), 100_00, "saving", 2, 450_00),
        (date(2026, 4, 15), 100_00, "saving", 3, 300_00),
        (date(2026, 1, 31), 0, "saving", 1, 1000_00),
        (date(2026, 1, 31), 100_00, "saving", 1, 900_00),
        (None, 100_00, "open", None, None),
        (date(2026, 1, 14), 0, "late", None, None),
        (date(2026, 1, 14), 1000_00, "reached", None, None),
    ],
)
def test_goal_status(
    due: date | None, saved: int, state: str, months: int | None, monthly: int | None
) -> None:
    goal = Goal(id=1, name="Trip", target_paise=1000_00, due=due)
    goal.entries = [GoalEntry(amount_paise=saved, date=TODAY)] if saved else []
    status = goal_status(goal, TODAY)
    assert (status.state, status.months_left, status.monthly_paise) == (state, months, monthly)


def test_usual_left_over_skips_months_without_records(session: Session) -> None:
    assert usual_left_over(session, TODAY) is None
    account(session, "Bank", 0, ("2025-12-02", 500), ("2025-12-29", -200), ("2026-01-02", -9))
    assert usual_left_over(session, TODAY) == 300


def test_usual_left_over_skips_half_a_month(session: Session) -> None:
    """A month whose salary is on record and whose spending is not would look like a fortune."""
    moves = [(f"2025-{month}-{day}", paise) for month in ("10", "11") for day, paise in
             (("01", 500), ("15", -200), ("29", -200))]  # fmt: skip
    account(session, "Bank", 0, *moves, ("2025-12-01", 500), ("2025-12-10", -50))
    assert usual_left_over(session, TODAY) == 100


def test_a_card_alone_says_nothing_about_income_or_a_balance(session: Session) -> None:
    spent = [(f"2025-{month}-{day}", -100) for month in ("10", "11", "12") for day in ("01", "30")]
    account(session, "Card", 0, *spent, kind="card")
    assert usual_left_over(session, TODAY) is None
    assert forecast(session, TODAY, 30) is None
    # With what came in at the bank on the same days, both have an answer.
    account(session, "Bank", 0, *((day, 300) for day, _ in spent))
    assert usual_left_over(session, TODAY) == 400
    assert forecast(session, TODAY, 30)


def test_forecast(session: Session) -> None:
    start = date(2026, 1, 5)
    bank = Account(name="Bank", kind="bank", opening_paise=100_000)
    session.add(bank)
    session.flush()

    def add(day: date, who: str, paise: int) -> None:
        session.add(
            Transaction(account_id=bank.id, date=day, description=who, merchant=who,
                        amount_paise=paise, fingerprint=f"{who}{day}")
        )  # fmt: skip

    for month in (1, 2, 3):
        add(date(2026, month, 5), "Landlord", -30_000)
        add(date(2026, month, 7), "Employer", 50_000)
    today = date(2026, 3, 15)
    span = (today - start).days + 1
    add(date(2026, 3, 13), "Shoes", -100 * span)
    session.flush()

    result = forecast(session, today, 30)
    assert result
    assert result.start_paise == 100_000 + 60_000 - 100 * span
    assert result.daily_paise == -100
    assert [(e.date, e.merchant) for e in result.events] == [
        (date(2026, 4, 5), "Landlord"),
        (date(2026, 4, 7), "Employer"),
    ]
    assert result.balances[-1] == result.start_paise - 30 * 100 + 20_000
    assert result.lowest_date == date(2026, 4, 6)
    assert result.lowest_paise == result.start_paise - 22 * 100 - 30_000
    assert result.guessed_from is None


def test_forecast_needs_history(session: Session) -> None:
    assert forecast(session, TODAY, 30) is None
    account(session, "Bank", 0, ((TODAY - timedelta(days=27)).isoformat(), -5))
    assert forecast(session, TODAY, 30) is None


def test_goal_endpoints(api: Api) -> None:
    goal = api.client.post("/api/goals", json={"name": "Trip", "target_paise": 1000}).json()
    path = f"/api/goals/{goal['id']}"
    added = api.client.post(f"{path}/entries", json={"date": "2026-01-01", "amount_paise": 400})
    assert added.json()["saved_paise"] == 400
    for bad in (-500, 0):
        entry = {"date": "2026-01-01", "amount_paise": bad}
        assert api.client.post(f"{path}/entries", json=entry).status_code == 422
    changed = api.client.put(path, json={"name": "Trip", "target_paise": 400, "due": None})
    assert changed.json()["state"] == "reached"
    assert api.client.get("/api/goals").json()["goals"] == [changed.json()]
    assert api.client.delete(path).status_code == 204
    assert api.client.get("/api/goals").json()["goals"] == []


def test_holding_endpoints(api: Api) -> None:
    fund = api.client.post("/api/holdings", json={"name": "Fund"}).json()
    path = f"/api/holdings/{fund['id']}"
    for value in (100, 250):
        body = {"date": "2026-01-05", "value_paise": value}
        assert api.client.post(f"{path}/values", json=body).status_code == 204
    [listed] = api.client.get("/api/holdings").json()
    assert [v["value_paise"] for v in listed["values"]] == [250]
    [worth] = api.client.get("/api/net-worth?month=2026-01&months=1").json()
    assert worth["net_paise"] == 250
    value_id = listed["values"][0]["id"]
    assert api.client.delete(f"/api/holdings/99/values/{value_id}").status_code == 404
    assert api.client.delete(f"{path}/values/{value_id}").status_code == 204
    assert api.client.delete(path).status_code == 204
    assert api.client.post(f"{path}/values", json=body).status_code == 404
    assert api.client.get("/api/forecast").json() is None


def test_backup_copies_everything(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    source, target = str(tmp_path / "a.db"), str(tmp_path / "b.db")
    assert main(["backup", target, "--db", source]) == 1
    main(["demo", "--db", source])
    assert main(["backup", target, "--db", source]) == 0
    counts = []
    for path in (source, target):
        with closing(sqlite3.connect(path)) as database:
            counts.append(database.execute("select count(*) from transactions").fetchone())
    assert counts[0] == counts[1] and counts[0][0] > 400
    assert main(["backup", target, "--db", source]) == 1
    assert "already exists" in capsys.readouterr().err
