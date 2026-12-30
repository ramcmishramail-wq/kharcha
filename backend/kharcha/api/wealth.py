"""Net worth, savings goals and the forecast."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Query
from sqlalchemy import select

from kharcha.api.deps import Db, Month, get_or_404, name_is_free
from kharcha.api.schemas import (
    ForecastOut,
    GoalEntryIn,
    GoalIn,
    GoalOut,
    GoalsOut,
    HoldingIn,
    HoldingOut,
    NetWorthOut,
    ValueIn,
)
from kharcha.models import Goal, GoalEntry, Holding, Valuation
from kharcha.services import wealth
from kharcha.services.ledger import NotFound

router = APIRouter()


@router.get("/net-worth", response_model=list[NetWorthOut])
def net_worth(month: Month, db: Db, months: Annotated[int, Query(ge=1, le=120)] = 12) -> Any:
    return wealth.net_worth(db, month, months, date.today())


@router.get("/holdings", response_model=list[HoldingOut])
def list_holdings(db: Db) -> Any:
    return db.scalars(select(Holding).order_by(Holding.kind, Holding.name)).all()


@router.post("/holdings", response_model=HoldingOut, status_code=201)
def add_holding(body: HoldingIn, db: Db) -> Any:
    name_is_free(db, Holding, body.name)
    holding = Holding(**body.model_dump())
    db.add(holding)
    db.flush()
    return holding


@router.delete("/holdings/{holding_id}", status_code=204)
def delete_holding(holding_id: int, db: Db) -> None:
    db.delete(get_or_404(db, Holding, holding_id, "holding"))


@router.post("/holdings/{holding_id}/values", status_code=204)
def add_value(holding_id: int, body: ValueIn, db: Db) -> None:
    wealth.record_value(db, holding_id, body.date, body.value_paise)


@router.delete("/holdings/{holding_id}/values/{value_id}", status_code=204)
def delete_value(holding_id: int, value_id: int, db: Db) -> None:
    value = get_or_404(db, Valuation, value_id, "value")
    if value.holding_id != holding_id:
        raise NotFound("value")
    db.delete(value)


@router.get("/goals")
def list_goals(db: Db) -> GoalsOut:
    today = date.today()
    goals = db.scalars(select(Goal).order_by(Goal.due.is_(None), Goal.due, Goal.name))
    return GoalsOut(
        goals=[GoalOut.model_validate(wealth.goal_status(goal, today)) for goal in goals],
        usual_left_over_paise=wealth.usual_left_over(db, today),
    )


@router.post("/goals", response_model=GoalOut, status_code=201)
def add_goal(body: GoalIn, db: Db) -> Any:
    name_is_free(db, Goal, body.name)
    goal = Goal(**body.model_dump())
    db.add(goal)
    db.flush()
    return wealth.goal_status(goal, date.today())


@router.put("/goals/{goal_id}", response_model=GoalOut)
def edit_goal(goal_id: int, body: GoalIn, db: Db) -> Any:
    goal = get_or_404(db, Goal, goal_id, "goal")
    name_is_free(db, Goal, body.name, goal_id)
    goal.name, goal.target_paise, goal.due = body.name, body.target_paise, body.due
    return wealth.goal_status(goal, date.today())


@router.post("/goals/{goal_id}/entries", response_model=GoalOut)
def add_entry(goal_id: int, body: GoalEntryIn, db: Db) -> Any:
    goal = get_or_404(db, Goal, goal_id, "goal")
    wealth.check_goal_entry(goal, body.amount_paise)
    goal.entries.append(GoalEntry(date=body.date, amount_paise=body.amount_paise))
    db.flush()
    return wealth.goal_status(goal, date.today())


@router.delete("/goals/{goal_id}", status_code=204)
def delete_goal(goal_id: int, db: Db) -> None:
    db.delete(get_or_404(db, Goal, goal_id, "goal"))


@router.get("/forecast", response_model=ForecastOut | None)
def forecast(db: Db, days: Annotated[int, Query(ge=7, le=365)] = 60) -> Any:
    return wealth.forecast(db, date.today(), days)
