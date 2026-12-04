from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Integer,
    String,
    TIMESTAMP,
    UniqueConstraint,
    FetchedValue,
    text,
)
from sqlalchemy.dialects.mysql import BIGINT, DECIMAL
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base


class Service(Base):
    __tablename__ = "services"

    id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        primary_key=True,
        autoincrement=True,
    )
    service_name: Mapped[str] = mapped_column(
        String(100, collation="utf8mb4_unicode_ci"),
        nullable=False,
    )
    price: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), nullable=False)
    unit: Mapped[str] = mapped_column(
        String(20, collation="utf8mb4_unicode_ci"),
        nullable=False,
        server_default=text("'kg'"),
    )
    estimated_days: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        server_default=text("1"),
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

    order_details: Mapped[list[OrderDetail]] = relationship(back_populates="service")
    promotion_services: Mapped[list[PromotionService]] = relationship(
        back_populates="service",
    )

    __table_args__ = (
        UniqueConstraint("service_name", name="uq_services_name"),
        CheckConstraint("price >= 0", name="chk_services_price"),
        CheckConstraint("estimated_days >= 0", name="chk_services_days"),
        {"mysql_engine": "InnoDB"},
    )
