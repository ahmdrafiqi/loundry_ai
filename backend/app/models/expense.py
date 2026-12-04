from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    String,
    Text,
    TIMESTAMP,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.mysql import BIGINT, DATETIME, DECIMAL
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base


class Expense(Base):
    __tablename__ = "expenses"

    id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        primary_key=True,
        autoincrement=True,
    )
    category_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey(
            "expense_categories.id",
            name="fk_expenses_category",
            ondelete="RESTRICT",
            onupdate="CASCADE",
        ),
        nullable=False,
    )
    admin_id: Mapped[int | None] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey("admins.id", name="fk_expenses_admin", ondelete="RESTRICT"),
        nullable=True,
    )
    telegram_user_id: Mapped[int | None] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey(
            "telegram_users.id",
            name="fk_expenses_telegram",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )
    expense_code: Mapped[str] = mapped_column(
        String(30, collation="utf8mb4_unicode_ci"),
        nullable=False,
    )
    description: Mapped[str] = mapped_column(
        Text(collation="utf8mb4_unicode_ci"),
        nullable=False,
    )
    amount: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), nullable=False)
    expense_date: Mapped[datetime] = mapped_column(
        DATETIME,
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )
    notes: Mapped[str | None] = mapped_column(
        Text(collation="utf8mb4_unicode_ci"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP,
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )

    category: Mapped[ExpenseCategory] = relationship(back_populates="expenses")
    admin: Mapped[Admin | None] = relationship(back_populates="expenses")
    telegram_user: Mapped[TelegramUser | None] = relationship(
        back_populates="expenses",
    )

    __table_args__ = (
        UniqueConstraint("expense_code", name="uq_expenses_code"),
        Index("idx_expenses_category", "category_id"),
        Index("idx_expenses_date", "expense_date"),
        CheckConstraint("amount > 0", name="chk_expenses_amount"),
        CheckConstraint(
            "(admin_id IS NOT NULL AND telegram_user_id IS NULL) OR "
            "(admin_id IS NULL AND telegram_user_id IS NOT NULL)",
            name="chk_expenses_source",
        ),
        {"mysql_engine": "InnoDB"},
    )
