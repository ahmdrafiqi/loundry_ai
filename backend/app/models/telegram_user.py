from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, String, TIMESTAMP, UniqueConstraint, text
from sqlalchemy.dialects.mysql import BIGINT
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base


class TelegramUser(Base):
    __tablename__ = "telegram_users"

    id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        primary_key=True,
        autoincrement=True,
    )
    telegram_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    username: Mapped[str | None] = mapped_column(
        String(100, collation="utf8mb4_unicode_ci"),
        nullable=True,
    )
    full_name: Mapped[str] = mapped_column(
        String(150, collation="utf8mb4_unicode_ci"),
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

    orders: Mapped[list[Order]] = relationship(back_populates="telegram_user")
    expenses: Mapped[list[Expense]] = relationship(back_populates="telegram_user")
    chat_logs: Mapped[list[ChatLog]] = relationship(back_populates="telegram_user")

    __table_args__ = (
        UniqueConstraint("telegram_id", name="uq_telegram_users_telegram_id"),
        {"mysql_engine": "InnoDB"},
    )
