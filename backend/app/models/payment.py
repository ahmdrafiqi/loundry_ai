from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, Text, TIMESTAMP, text
from sqlalchemy.dialects.mysql import BIGINT, DATETIME, DECIMAL
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base


class Payment(Base):
    __tablename__ = "payments"

    id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        primary_key=True,
        autoincrement=True,
    )
    order_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey(
            "orders.id",
            name="fk_payments_order",
            ondelete="RESTRICT",
            onupdate="CASCADE",
        ),
        nullable=False,
    )
    amount: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), nullable=False)
    payment_method: Mapped[str] = mapped_column(
        String(30, collation="utf8mb4_unicode_ci"),
        nullable=False,
        server_default=text("'CASH'"),
    )
    payment_status: Mapped[str] = mapped_column(
        String(20, collation="utf8mb4_unicode_ci"),
        nullable=False,
        server_default=text("'BERHASIL'"),
    )
    payment_date: Mapped[datetime] = mapped_column(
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

    order: Mapped[Order] = relationship(back_populates="payments")

    __table_args__ = (
        Index("idx_payments_order", "order_id"),
        Index("idx_payments_date_status", "payment_date", "payment_status"),
        CheckConstraint("amount > 0", name="chk_payments_amount"),
        CheckConstraint(
            "payment_status IN ('BERHASIL','MENUNGGU','GAGAL','DIBATALKAN')",
            name="chk_payments_status",
        ),
        {"mysql_engine": "InnoDB"},
    )
