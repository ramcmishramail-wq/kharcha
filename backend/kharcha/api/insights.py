"""Imports, budgets and reports."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Any

from fastapi import (
    APIRouter,
    Depends,
    Form,
    HTTPException,
    Path,
    Query,
    Request,
    Response,
    UploadFile,
)
from sqlalchemy import and_, func, select

from kharcha.api.deps import Db, Month
from kharcha.api.downloads import csv_response, safe_cell
from kharcha.api.schemas import (
    BehindOut,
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
    YearOut,
)
from kharcha.models import Account, ImportBatch, Transaction
from kharcha.money import to_plain
from kharcha.months import first_day, last_day, shift
from kharcha.services import budgets, importer, recurring, reports
from kharcha.services.records import known_from, known_until
from kharcha.statements import DateOrder

router = APIRouter()

# Used to open the file and then forgotten. It is never stored or logged.
Password = Annotated[str | None, Form(max_length=200)]


def _reading(
    password: Password = None,
    order: Annotated[DateOrder | None, Form()] = None,
    swap: Annotated[bool | None, Form()] = None,
) -> importer.Reading:
    return importer.Reading(password, order, swap)


Reading = Annotated[importer.Reading, Depends(_reading)]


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
    request: Request,
    account_id: Annotated[int, Form()],
    file: UploadFile,
    db: Db,
    reading: Reading,
) -> PreviewOut:
    result = importer.preview_import(db, account_id, _read_upload(request, file), reading)
    check = result.statement.balance_check
    return PreviewOut(
        columns=result.statement.columns,
        date_format=result.statement.date_format,
        date_order=result.statement.date_order,
        either_order=result.statement.either_order,
        date_is_guess=result.date_is_guess,
        swapped=result.statement.swapped,
        new=len(result.new_rows),
        duplicates=len(result.rows) - len(result.new_rows),
        balances_checked=check.checked if check else 0,
        balance_breaks=check.broken_places if check else [],
        unreadable=[UnreadableOut.model_validate(row) for row in result.statement.unreadable],
        rows=[
            PreviewRowOut(
                place=item.row.place,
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
def commit(
    request: Request,
    account_id: Annotated[int, Form()],
    file: UploadFile,
    db: Db,
    reading: Reading,
) -> Any:
    data = _read_upload(request, file)
    return importer.commit_import(db, account_id, file.filename or "statement.csv", data, reading)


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
    ends = known_until(db, today)
    since, until = known_from(db) or today, max(ends.values(), default=today)
    shown = min(today, last_day(month))
    unsorted = and_(Transaction.category_id.is_(None), Transaction.category_source != "split")
    transactions, needs_category = db.execute(
        select(func.count(), func.count().filter(unsorted))
        .select_from(Transaction)
        .where(Transaction.date.between(first_day(month), last_day(month)))
    ).one()
    return OverviewOut(
        month=month,
        total=MonthTotalOut.model_validate(current),
        previous=MonthTotalOut.model_validate(previous),
        transactions=transactions,
        needs_category=needs_category,
        categories=[
            CategoryTotalOut.model_validate(c) for c in reports.by_category(db, month, today)
        ],
        merchants=[MerchantTotalOut.model_validate(m) for m in reports.top_merchants(db, month)],
        running=reports.running_spend(db, month, since, until),
        running_previous=reports.running_spend(db, shift(month, -1), since, until),
        behind=[
            BehindOut(account=account.name, known_until=ends[account.id])
            for account in db.scalars(select(Account).order_by(Account.id))
            if account.kind != "cash" and account.id in ends and ends[account.id] < shown
        ],
    )


@router.get("/cashflow", response_model=list[MonthTotalOut])
def cashflow(month: Month, db: Db, months: Annotated[int, Query(ge=1, le=60)] = 12) -> Any:
    return reports.cashflow(db, month, months)


FinancialYear = Annotated[int, Path(ge=1970, le=2098, description="The year it starts in")]


@router.get("/years/{year}", response_model=YearOut)
def financial_year(year: FinancialYear, db: Db) -> Any:
    """April to March, by category."""
    return reports.financial_year(db, year)


@router.get("/years/{year}/export")
def export_year(year: FinancialYear, db: Db) -> Response:
    table = reports.financial_year(db, year)
    rows = [["", "Category", *table.months, "Total", "Year before"]]
    for kind, lines in (("Income", table.income), ("Spending", table.spending)):
        for line in lines:
            amounts = [*line.months, line.total_paise, line.previous_paise]
            rows.append([kind, safe_cell(line.name), *map(to_plain, amounts)])
    return csv_response(rows, f"year-{year}-{(year + 1) % 100:02d}.csv")


@router.get("/recurring", response_model=list[RecurringOut])
def list_recurring(db: Db) -> Any:
    return recurring.find_recurring(db, date.today())
