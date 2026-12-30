"""Shapes of requests and responses."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
# Up to one lakh crore rupees, comfortably inside what JavaScript can count exactly.
Paise = Annotated[int, Field(ge=-(10**14), le=10**14)]
PositivePaise = Annotated[int, Field(ge=0, le=10**14)]


class Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class AccountIn(BaseModel):
    name: Name
    kind: Literal["bank", "card", "cash"] = "bank"
    opening_paise: Paise = 0


class GapOut(Out):
    kind: Literal["missing", "extra"]
    after: date
    before: date
    amount_paise: int


class CheckOut(Out):
    as_of: date
    stated_paise: int
    ledger_paise: int
    opening_paise: int
    gaps: list[GapOut]


class AccountOut(Out):
    id: int
    name: str
    kind: str
    opening_paise: int
    balance_paise: int
    transactions: int
    last_date: date | None
    check: CheckOut | None = None


class CategoryIn(BaseModel):
    name: Name
    kind: Literal["expense", "income", "transfer"] = "expense"


class CategoryOut(Out):
    id: int
    name: str
    kind: str


class RuleIn(BaseModel):
    match: Literal["contains", "merchant", "regex"] = "contains"
    pattern: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    direction: Literal["any", "in", "out"] = "any"
    min_paise: PositivePaise | None = None
    max_paise: PositivePaise | None = None
    category_id: int

    @model_validator(mode="after")
    def _sensible(self) -> RuleIn:
        if not self.pattern.strip():
            raise ValueError("The text to look for is empty.")
        if self.match == "regex":
            try:
                re.compile(self.pattern)
            except re.error as exc:
                raise ValueError(f"That regular expression is not valid: {exc}") from exc
        if None not in (self.min_paise, self.max_paise) and self.min_paise > self.max_paise:  # type: ignore[operator]
            raise ValueError("The smallest amount is larger than the largest.")
        return self


class RuleOut(Out):
    id: int
    position: int
    match: str
    pattern: str
    direction: str
    min_paise: int | None
    max_paise: int | None
    category_id: int


class RuleSaved(BaseModel):
    rule: RuleOut
    recategorised: int


class SplitOut(Out):
    category_id: int
    amount_paise: int


class TransactionOut(Out):
    id: int
    account_id: int
    account: str
    date: date
    description: str
    merchant: str
    amount_paise: int
    category_id: int | None
    category: str | None
    category_source: str
    confidence: float | None
    # Whether the other half of a transfer is on record as well.
    matched: bool
    note: str
    splits: list[SplitOut]


class TransactionPage(BaseModel):
    items: list[TransactionOut]
    total: int
    money_in_paise: int
    money_out_paise: int


class TransactionIn(BaseModel):
    account_id: int
    date: date
    description: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
    ]
    amount_paise: Paise
    category_id: int | None = None
    note: Annotated[str, StringConstraints(max_length=500)] = ""


class TransactionPatch(BaseModel):
    """Only the fields sent are changed. Sending a null category clears it."""

    category_id: int | None = None
    note: Annotated[str, StringConstraints(max_length=500)] | None = None
    remember: bool = Field(
        default=False, description="Also make a rule sending this merchant to the category."
    )


class SplitPart(BaseModel):
    category_id: int
    amount_paise: Paise


class SplitIn(BaseModel):
    parts: Annotated[list[SplitPart], Field(max_length=20)]


class Patched(BaseModel):
    transaction: TransactionOut
    recategorised: int


class BulkCategorise(BaseModel):
    ids: Annotated[list[int], Field(min_length=1, max_length=500)]
    category_id: int | None


class PreviewRowOut(BaseModel):
    place: str
    date: date
    description: str
    merchant: str
    amount_paise: int
    category_id: int | None
    category_source: str
    duplicate: bool


class UnreadableOut(Out):
    place: str
    reason: str
    text: str


class PreviewOut(BaseModel):
    columns: dict[str, str]
    date_format: str
    date_order: Literal["day", "month"] | None
    # Whether the dates fit both orders, and if so whether nothing but habit settled it.
    either_order: bool
    date_is_guess: bool
    swapped: bool
    new: int
    duplicates: int
    balances_checked: int
    balance_breaks: list[str]
    unreadable: list[UnreadableOut]
    rows: list[PreviewRowOut]


class ImportOut(Out):
    id: int
    account_id: int
    filename: str
    created_at: datetime
    added: int
    duplicates: int
    unreadable: int


class BudgetIn(BaseModel):
    limit_paise: PositivePaise
    rollover: bool = False


class BudgetOut(Out):
    category_id: int
    name: str
    limit_paise: int
    rollover: bool
    carried_paise: int
    available_paise: int
    spent_paise: int
    projected_paise: int | None
    state: Literal["ok", "at_risk", "over"]


class MonthTotalOut(Out):
    month: str
    income_paise: int
    spending_paise: int
    net_paise: int


class CategoryTotalOut(Out):
    category_id: int | None
    name: str
    spending_paise: int
    count: int
    usual_paise: int | None


class MerchantTotalOut(Out):
    merchant: str
    spending_paise: int
    count: int


class BehindOut(BaseModel):
    """An account whose records stop before the month does, or before today."""

    account: str
    known_until: date


class OverviewOut(BaseModel):
    month: str
    total: MonthTotalOut
    previous: MonthTotalOut
    transactions: int
    needs_category: int
    categories: list[CategoryTotalOut]
    merchants: list[MerchantTotalOut]
    running: list[int | None]
    running_previous: list[int | None]
    behind: list[BehindOut]


class RecurringOut(Out):
    merchant: str
    category: str | None
    rhythm: str
    payments: int
    last_date: date
    last_paise: int
    typical_paise: int
    varies: bool
    previous_paise: int | None
    changed_on: date | None
    next_date: date
    active: bool
    yearly_paise: int


class NetWorthOut(Out):
    month: str
    owned_paise: int
    owed_paise: int
    net_paise: int


class HoldingIn(BaseModel):
    name: Name
    kind: Literal["asset", "debt"] = "asset"


class ValuationOut(Out):
    id: int
    date: date
    value_paise: int


class HoldingOut(Out):
    id: int
    name: str
    kind: str
    values: list[ValuationOut]


class ValueIn(BaseModel):
    date: date
    value_paise: PositivePaise


class GoalIn(BaseModel):
    name: Name
    target_paise: Annotated[int, Field(gt=0, le=10**14)]
    due: date | None = None


class GoalOut(Out):
    id: int
    name: str
    target_paise: int
    due: date | None
    saved_paise: int
    months_left: int | None
    monthly_paise: int | None
    state: Literal["open", "saving", "reached", "late"]


class GoalsOut(BaseModel):
    goals: list[GoalOut]
    usual_left_over_paise: int | None


class GoalEntryIn(BaseModel):
    date: date
    amount_paise: Paise


class ForecastEventOut(Out):
    date: date
    merchant: str
    amount_paise: int


class ForecastOut(Out):
    start_paise: int
    daily_paise: int
    balances: list[int]
    events: list[ForecastEventOut]
    lowest_paise: int
    lowest_date: date
    guessed_from: date | None


class YearLineOut(Out):
    category_id: int | None
    name: str
    months: list[int]
    total_paise: int
    previous_paise: int


class YearOut(Out):
    months: list[str]
    income: list[YearLineOut]
    spending: list[YearLineOut]
