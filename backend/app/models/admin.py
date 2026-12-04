from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, FetchedValue, String, TIMESTAMP, UniqueConstraint, text
from sqlalchemy.dialects.mysql import BIGINT
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base


class Admin(Base):
    __tablename__ = "admins"

    id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        primary_key=True,
        autoincrement=True,
    )
    name: Mapped[str] = mapped_column(
        String(100, collation="utf8mb4_unicode_ci"),
        nullable=False,
    )
    email: Mapped[str] = mapped_column(
        String(150, collation="utf8mb4_unicode_ci"),
        nullable=False,
    )
    password: Mapped[str] = mapped_column(
        String(255, collation="utf8mb4_unicode_ci"),
        nullable=False,
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=text("1"),
    )
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP,
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )
    updated_at: Mapped[datetime] = mapped_column(
        TIMESTAMP,
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP"),
        server_onupdate=FetchedValue(),
    )

    orders: Mapped[list[Order]] = relationship(back_populates="admin")
    expenses: Mapped[list[Expense]] = relationship(back_populates="admin")
    promotions: Mapped[list[Promotion]] = relationship(back_populates="admin")

    __table_args__ = (
        UniqueConstraint("email", name="uq_admins_email"),
        {"mysql_engine": "InnoDB"},
    )
