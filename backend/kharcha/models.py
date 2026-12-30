"""Database tables."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Literal

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    MetaData,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

LAYOUT_LENGTH = 300


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(column_0_label)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )


class Account(Base):
    __tablename__ = "accounts"
    __table_args__ = (CheckConstraint("kind IN ('bank', 'card', 'cash')", name="kind"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    kind: Mapped[str] = mapped_column(String(10), default="bank")
    opening_paise: Mapped[int] = mapped_column(default=0)


class Category(Base):
    """``kind`` decides how a category counts: spending, earnings, or money merely moved."""

    __tablename__ = "categories"
    __table_args__ = (CheckConstraint("kind IN ('expense', 'income', 'transfer')", name="kind"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(60), unique=True)
    kind: Mapped[str] = mapped_column(String(10), default="expense")


class Rule(Base):
    """Send matching transactions to a category. The lowest ``position`` wins."""

    __tablename__ = "rules"
    __table_args__ = (
        CheckConstraint("match IN ('contains', 'merchant', 'regex')", name="match"),
        CheckConstraint("direction IN ('any', 'in', 'out')", name="direction"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    position: Mapped[int] = mapped_column(index=True)
    match: Mapped[str] = mapped_column(String(10), default="contains")
    pattern: Mapped[str] = mapped_column(String(200))
    direction: Mapped[str] = mapped_column(String(4), default="any")
    min_paise: Mapped[int | None]
    max_paise: Mapped[int | None]
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id", ondelete="CASCADE"))


class ImportBatch(Base):
    """``layout`` names the kind of file. The two columns after it say how it had to be read."""

    __tablename__ = "imports"

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"))
    filename: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    added: Mapped[int] = mapped_column(default=0)
    duplicates: Mapped[int] = mapped_column(default=0)
    unreadable: Mapped[int] = mapped_column(default=0)
    layout: Mapped[str] = mapped_column(String(LAYOUT_LENGTH), default="")
    date_order: Mapped[Literal["day", "month"] | None] = mapped_column(String(5))
    swapped: Mapped[bool] = mapped_column(default=False)


class Transaction(Base):
    """One line of a statement. Money out is negative, money in is positive."""

    __tablename__ = "transactions"
    __table_args__ = (
        UniqueConstraint("account_id", "fingerprint"),
        CheckConstraint(
            "category_source IN ('none', 'rule', 'learned', 'manual', 'transfer', 'split')",
            name="category_source",
        ),
        Index("ix_transactions_category_date", "category_id", "date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"))
    import_id: Mapped[int | None] = mapped_column(
        ForeignKey("imports.id", ondelete="CASCADE"), index=True
    )
    date: Mapped[date] = mapped_column(Date, index=True)
    description: Mapped[str] = mapped_column(String(500))
    merchant: Mapped[str] = mapped_column(String(120), index=True)
    amount_paise: Mapped[int]
    balance_paise: Mapped[int | None]
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey("categories.id", ondelete="SET NULL")
    )
    category_source: Mapped[str] = mapped_column(String(10), default="none")
    confidence: Mapped[float | None]
    transfer_peer_id: Mapped[int | None] = mapped_column(
        ForeignKey("transactions.id", ondelete="SET NULL")
    )
    note: Mapped[str] = mapped_column(String(500), default="")
    fingerprint: Mapped[str] = mapped_column(String(64))

    category: Mapped[Category | None] = relationship(lazy="joined")
    account: Mapped[Account] = relationship(lazy="joined")
    splits: Mapped[list[Split]] = relationship(
        lazy="selectin", cascade="all, delete-orphan", passive_deletes=True, order_by="Split.id"
    )


class Split(Base):
    """Part of a transaction that covers several categories, such as a supermarket bill.

    A split transaction has no category of its own. Its parts always add up to its amount.
    """

    __tablename__ = "splits"

    id: Mapped[int] = mapped_column(primary_key=True)
    transaction_id: Mapped[int] = mapped_column(
        ForeignKey("transactions.id", ondelete="CASCADE"), index=True
    )
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id"), index=True)
    amount_paise: Mapped[int]

    category: Mapped[Category] = relationship(lazy="joined")


class Budget(Base):
    """A monthly limit that applies from ``start_month`` until a later row replaces it."""

    __tablename__ = "budgets"
    __table_args__ = (
        UniqueConstraint("category_id", "start_month"),
        CheckConstraint("limit_paise >= 0", name="limit"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id", ondelete="CASCADE"))
    start_month: Mapped[str] = mapped_column(String(7))
    limit_paise: Mapped[int]
    rollover: Mapped[bool] = mapped_column(default=False)


class Holding(Base):
    """Something owned or owed that has no statements here, such as a provident fund or a loan."""

    __tablename__ = "holdings"
    __table_args__ = (CheckConstraint("kind IN ('asset', 'debt')", name="kind"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    kind: Mapped[str] = mapped_column(String(10), default="asset")

    values: Mapped[list[Valuation]] = relationship(
        lazy="selectin", cascade="all, delete-orphan", passive_deletes=True,
        order_by="Valuation.date",
    )  # fmt: skip


class Valuation(Base):
    """What a holding was worth on a day. It stays at that value until the next one."""

    __tablename__ = "valuations"
    __table_args__ = (
        UniqueConstraint("holding_id", "date"),
        CheckConstraint("value_paise >= 0", name="value"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    holding_id: Mapped[int] = mapped_column(ForeignKey("holdings.id", ondelete="CASCADE"))
    date: Mapped[date] = mapped_column(Date)
    value_paise: Mapped[int]


class Goal(Base):
    __tablename__ = "goals"
    __table_args__ = (CheckConstraint("target_paise > 0", name="target"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    target_paise: Mapped[int]
    due: Mapped[date | None] = mapped_column(Date)

    entries: Mapped[list[GoalEntry]] = relationship(
        lazy="selectin", cascade="all, delete-orphan", passive_deletes=True,
        order_by="GoalEntry.date, GoalEntry.id",
    )  # fmt: skip


class GoalEntry(Base):
    """Money set aside for a goal, or taken back out when negative."""

    __tablename__ = "goal_entries"
    __table_args__ = (CheckConstraint("amount_paise != 0", name="amount"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    goal_id: Mapped[int] = mapped_column(ForeignKey("goals.id", ondelete="CASCADE"), index=True)
    date: Mapped[date] = mapped_column(Date)
    amount_paise: Mapped[int]
