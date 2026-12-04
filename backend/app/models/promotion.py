from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    TIMESTAMP,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.mysql import BIGINT, DATETIME, DECIMAL
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base


class Promotion(Base):
    __tablename__ = "promotions"

    id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        primary_key=True,
        autoincrement=True,
    )
    admin_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey(
            "admins.id",
            name="fk_promotions_admin",
            ondelete="RESTRICT",
            onupdate="CASCADE",
        ),
        nullable=False,
    )
    promo_name: Mapped[str] = mapped_column(
        String(100, collation="utf8mb4_unicode_ci"),
        nullable=False,
    )
    promo_code: Mapped[str] = mapped_column(
        String(30, collation="utf8mb4_unicode_ci"),
        nullable=False,
    )
    description: Mapped[str | None] = mapped_column(
        Text(collation="utf8mb4_unicode_ci"),
        nullable=True,
    )
    discount_type: Mapped[str] = mapped_column(
        String(20, collation="utf8mb4_unicode_ci"),
        nullable=False,
    )
    discount_value: Mapped[Decimal] = mapped_column(
        DECIMAL(12, 2),
        nullable=False,
    )
    minimum_transaction: Mapped[Decimal] = mapped_column(
        DECIMAL(12, 2),
        nullable=False,
        server_default=text("0"),
    )
    maximum_discount: Mapped[Decimal | None] = mapped_column(
        DECIMAL(12, 2),
        nullable=True,
    )
    start_date: Mapped[datetime] = mapped_column(DATETIME, nullable=False)
    end_date: Mapped[datetime] = mapped_column(DATETIME, nullable=False)
    usage_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)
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

    admin: Mapped[Admin] = relationship(back_populates="promotions")
    promotion_services: Mapped[list[PromotionService]] = relationship(
        back_populates="promotion",
    )
    promo_redemptions: Mapped[list[PromoRedemption]] = relationship(
        back_populates="promotion",
    )

    __table_args__ = (
        UniqueConstraint("promo_code", name="uq_promotions_code"),
        Index("idx_promotions_period", "start_date", "end_date"),
        CheckConstraint(
            "discount_type IN ('PERCENTAGE','FIXED')",
            name="chk_promotions_type",
        ),
        CheckConstraint(
            "discount_value > 0 AND "
            "(discount_type <> 'PERCENTAGE' OR discount_value <= 100)",
            name="chk_promotions_value",
        ),
        CheckConstraint(
            "minimum_transaction >= 0",
            name="chk_promotions_min",
        ),
        CheckConstraint(
            "maximum_discount IS NULL OR maximum_discount > 0",
            name="chk_promotions_max",
        ),
        CheckConstraint("end_date > start_date", name="chk_promotions_dates"),
        CheckConstraint(
            "usage_limit IS NULL OR usage_limit > 0",
            name="chk_promotions_limit",
        ),
        {"mysql_engine": "InnoDB"},
    )
