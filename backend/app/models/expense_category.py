from __future__ import annotations

from sqlalchemy import String, Text, UniqueConstraint
from sqlalchemy.dialects.mysql import BIGINT
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base


class ExpenseCategory(Base):
    __tablename__ = "expense_categories"

    id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        primary_key=True,
        autoincrement=True,
    )
    category_name: Mapped[str] = mapped_column(
        String(100, collation="utf8mb4_unicode_ci"),
        nullable=False,
    )
    description: Mapped[str | None] = mapped_column(
        Text(collation="utf8mb4_unicode_ci"),
        nullable=True,
    )

    expenses: Mapped[list[Expense]] = relationship(back_populates="category")

    __table_args__ = (
        UniqueConstraint("category_name", name="uq_expense_categories_name"),
        {"mysql_engine": "InnoDB"},
    )
