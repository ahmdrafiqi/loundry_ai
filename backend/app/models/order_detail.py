from __future__ import annotations

from decimal import Decimal

from sqlalchemy import CheckConstraint, ForeignKey, Index, Text
from sqlalchemy.dialects.mysql import BIGINT, DECIMAL
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base


class OrderDetail(Base):
    __tablename__ = "order_details"

    id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        primary_key=True,
        autoincrement=True,
    )
    order_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey(
            "orders.id",
            name="fk_od_order",
            ondelete="RESTRICT",
            onupdate="CASCADE",
        ),
        nullable=False,
    )
    service_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey(
            "services.id",
            name="fk_od_service",
            ondelete="RESTRICT",
            onupdate="CASCADE",
        ),
        nullable=False,
    )
    quantity: Mapped[Decimal] = mapped_column(DECIMAL(10, 2), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), nullable=False)
    subtotal: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), nullable=False)
    description: Mapped[str | None] = mapped_column(
        Text(collation="utf8mb4_unicode_ci"),
        nullable=True,
    )

    order: Mapped[Order] = relationship(back_populates="details")
    service: Mapped[Service] = relationship(back_populates="order_details")

    __table_args__ = (
        Index("idx_od_order", "order_id"),
        Index("idx_od_service", "service_id"),
        CheckConstraint("quantity > 0", name="chk_od_quantity"),
        CheckConstraint(
            "unit_price >= 0 AND subtotal >= 0",
            name="chk_od_price",
        ),
        {"mysql_engine": "InnoDB"},
    )
