from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    FetchedValue,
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


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        primary_key=True,
        autoincrement=True,
    )
    order_code: Mapped[str] = mapped_column(
        String(30, collation="utf8mb4_unicode_ci"),
        nullable=False,
    )
    customer_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey(
            "customers.id",
            name="fk_orders_customer",
            ondelete="RESTRICT",
            onupdate="CASCADE",
        ),
        nullable=False,
    )
    admin_id: Mapped[int | None] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey("admins.id", name="fk_orders_admin", ondelete="RESTRICT"),
        nullable=True,
    )
    telegram_user_id: Mapped[int | None] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey(
            "telegram_users.id",
            name="fk_orders_telegram",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )
    order_date: Mapped[datetime] = mapped_column(
        DATETIME,
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )
    estimated_completion: Mapped[datetime | None] = mapped_column(
        DATETIME,
        nullable=True,
    )
    subtotal: Mapped[Decimal] = mapped_column(
        DECIMAL(12, 2),
        nullable=False,
        server_default=text("0"),
    )
    discount_amount: Mapped[Decimal] = mapped_column(
        DECIMAL(12, 2),
        nullable=False,
        server_default=text("0"),
    )
    total_amount: Mapped[Decimal] = mapped_column(
        DECIMAL(12, 2),
        nullable=False,
        server_default=text("0"),
    )
    status: Mapped[str] = mapped_column(
        String(30, collation="utf8mb4_unicode_ci"),
        nullable=False,
        server_default=text("'Menunggu'"),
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
    updated_at: Mapped[datetime] = mapped_column(
        TIMESTAMP,
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP"),
        server_onupdate=FetchedValue(),
    )

    customer: Mapped[Customer] = relationship(back_populates="orders")
    admin: Mapped[Admin | None] = relationship(back_populates="orders")
    telegram_user: Mapped[TelegramUser | None] = relationship(
        back_populates="orders",
    )
    details: Mapped[list[OrderDetail]] = relationship(back_populates="order")
    payments: Mapped[list[Payment]] = relationship(back_populates="order")
    promo_redemption: Mapped[PromoRedemption | None] = relationship(
        back_populates="order",
        uselist=False,
    )
    receipt: Mapped[Receipt | None] = relationship(
        back_populates="order",
        uselist=False,
    )

    __table_args__ = (
        UniqueConstraint("order_code", name="uq_orders_code"),
        Index("idx_orders_customer", "customer_id"),
        Index("idx_orders_status", "status"),
        Index("idx_orders_date", "order_date"),
        CheckConstraint(
            "(admin_id IS NOT NULL AND telegram_user_id IS NULL) OR "
            "(admin_id IS NULL AND telegram_user_id IS NOT NULL)",
            name="chk_orders_source",
        ),
        CheckConstraint(
            "status IN ('Menunggu','Diproses','Siap Diambil','Selesai','Dibatalkan')",
            name="chk_orders_status",
        ),
        CheckConstraint(
            "subtotal >= 0 AND discount_amount >= 0 AND total_amount >= 0 "
            "AND discount_amount <= subtotal",
            name="chk_orders_amounts",
        ),
        {"mysql_engine": "InnoDB"},
    )
