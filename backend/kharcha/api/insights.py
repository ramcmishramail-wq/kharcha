"""Imports, budgets and reports."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Form, HTTPException, Query, Request, UploadFile
from sqlalchemy import func, select

from kharcha.api.deps import Db, Month
from kharcha.api.schemas import (
    BudgetIn,
    BudgetOut,
    CategoryTotalOut,
    ImportOut,
    MerchantTotalOut,
    MonthTotalOut,
    OverviewOut,
    PreviewOut,
    PreviewRowOut,
    RecurringOut,
    UnreadableOut,
)
from kharcha.models import ImportBatch, Transaction
from kharcha.months import first_day, last_day, shift
from kharcha.services import budgets, importer, recurring, reports

router = APIRouter()


def _read_upload(request: Request, file: UploadFile) -> bytes:
    limit: int = request.app.state.settings.max_upload_bytes
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"The file is larger than {limit // 1024 // 1024} MB.")
    return data


@router.get("/imports", response_model=list[ImportOut])
def list_imports(db: Db) -> Any:
    return db.scalars(select(ImportBatch).order_by(ImportBatch.id.desc())).all()


@router.post("/imports/preview")
def preview(
    request: Request, account_id: Annotated[int, Form()], file: UploadFile, db: Db
) -> PreviewOut:
    result = importer.preview_import(db, account_id, _read_upload(request, file))
    check = result.statement.balance_check
    return PreviewOut(
        columns=result.statement.columns,
        date_format=result.statement.date_format,
        date_is_guess=result.statement.date_is_guess,
        new=len(result.new_rows),
        duplicates=len(result.rows) - len(result.new_rows),
        balances_checked=check.checked if check else 0,
        balance_breaks=check.broken_lines if check else [],
        unreadable=[UnreadableOut.model_validate(row) for row in result.statement.unreadable],
        rows=[
            PreviewRowOut(
                line=item.row.line,
                date=item.row.date,
                description=item.row.description,
                merchant=item.merchant,
                amount_paise=item.row.amount_paise,
                category_id=item.choice.category_id if item.choice else None,
                category_source=item.choice.source if item.choice else "none",
                duplicate=item.duplicate,
            )
            for item in result.rows
        ],
    )


@router.post("/imports", response_model=ImportOut, status_code=201)
def commit(request: Request, account_id: Annotated[int, Form()], file: UploadFile, db: Db) -> Any:
    data = _read_upload(request, file)
    return importer.commit_import(db, account_id, file.filename or "statement.csv", data)


@router.delete("/imports/{import_id}")
def undo(import_id: int, db: Db) -> dict[str, int]:
    return {"removed": importer.undo_import(db, import_id)}


@router.get("/budgets", response_model=list[BudgetOut])
def list_budgets(month: Month, db: Db) -> Any:
    return budgets.budget_status(db, month, date.today())


@router.put("/budgets/{category_id}/{month}", status_code=204)
def save_budget(category_id: int, month: Month, body: BudgetIn, db: Db) -> None:
    """Set the limit from this month on. A limit of zero stops the budget."""
    budgets.set_budget(db, category_id, month, body.limit_paise, body.rollover)


@router.get("/overview")
def overview(month: Month, db: Db) -> OverviewOut:
    today = date.today()
    previous, current = reports.cashflow(db, month, 2)
    uncategorised = db.scalar(
        select(func.count())
        .select_from(Transaction)
        .where(
            Transaction.category_id.is_(None),
            Transaction.category_source != "split",
            Transaction.date.between(first_day(month), last_day(month)),
        )
    )
    return OverviewOut(
        month=month,
        total=MonthTotalOut.model_validate(current),
        previous=MonthTotalOut.model_validate(previous),
        needs_category=uncategorised or 0,
        categories=[CategoryTotalOut.model_validate(c) for c in reports.by_category(db, month)],
        merchants=[MerchantTotalOut.model_validate(m) for m in reports.top_merchants(db, month)],
        running=reports.running_spend(db, month, today),
        running_previous=reports.running_spend(db, shift(month, -1), today),
    )


@router.get("/cashflow", response_model=list[MonthTotalOut])
def cashflow(month: Month, db: Db, months: Annotated[int, Query(ge=1, le=60)] = 12) -> Any:
    return reports.cashflow(db, month, months)


@router.get("/recurring", response_model=list[RecurringOut])
def list_recurring(db: Db) -> Any:
    return recurring.find_recurring(db, date.today())


@router.get("/months")
def months_with_data(db: Db) -> dict[str, str | None]:
    """The first and last month on record, so the app knows how far it can page."""
    first, last = db.execute(select(func.min(Transaction.date), func.max(Transaction.date))).one()
    return {
        "first": f"{first:%Y-%m}" if first else None,
        "last": f"{last:%Y-%m}" if last else None,
        "today": f"{date.today():%Y-%m}",
    }
