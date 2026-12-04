from __future__ import annotations

from datetime import datetime

from sqlalchemy import ForeignKey, Index, String, Text, TIMESTAMP, text
from sqlalchemy.dialects.mysql import BIGINT
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base


class ChatLog(Base):
    __tablename__ = "chat_logs"

    id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        primary_key=True,
        autoincrement=True,
    )
    telegram_user_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey(
            "telegram_users.id",
            name="fk_chat_logs_user",
            ondelete="RESTRICT",
            onupdate="CASCADE",
        ),
        nullable=False,
    )
    message: Mapped[str] = mapped_column(
        Text(collation="utf8mb4_unicode_ci"),
        nullable=False,
    )
    detected_intent: Mapped[str | None] = mapped_column(
        String(100, collation="utf8mb4_unicode_ci"),
        nullable=True,
    )
    ai_response: Mapped[str | None] = mapped_column(
        Text(collation="utf8mb4_unicode_ci"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP,
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )

    telegram_user: Mapped[TelegramUser] = relationship(back_populates="chat_logs")

    __table_args__ = (
        Index("idx_chat_logs_user_time", "telegram_user_id", "created_at"),
        {"mysql_engine": "InnoDB"},
    )
