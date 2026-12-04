from __future__ import annotations

from datetime import datetime

from sqlalchemy import ForeignKey, String, UniqueConstraint, text
from sqlalchemy.dialects.mysql import BIGINT, DATETIME
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base


class Receipt(Base):
    __tablename__ = "receipts"

    id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        primary_key=True,
        autoincrement=True,
    )
    order_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey(
            "orders.id",
            name="fk_receipts_order",
            ondelete="RESTRICT",
            onupdate="CASCADE",
        ),
        nullable=False,
    )
    receipt_number: Mapped[str] = mapped_column(
        String(30, collation="utf8mb4_unicode_ci"),
        nullable=False,
    )
    pdf_path: Mapped[str] = mapped_column(
        String(255, collation="utf8mb4_unicode_ci"),
        nullable=False,
    )
    generated_at: Mapped[datetime] = mapped_column(
        DATETIME,
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )

    order: Mapped[Order] = relationship(back_populates="receipt")

    __table_args__ = (
        UniqueConstraint("order_id", name="uq_receipts_order"),
        UniqueConstraint("receipt_number", name="uq_receipts_number"),
        {"mysql_engine": "InnoDB"},
    )
