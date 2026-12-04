from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.mysql import BIGINT, DATETIME, DECIMAL
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base


class PromoRedemption(Base):
    __tablename__ = "promo_redemptions"

    id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        primary_key=True,
        autoincrement=True,
    )
    promotion_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey(
            "promotions.id",
            name="fk_redemptions_promotion",
            ondelete="RESTRICT",
            onupdate="CASCADE",
        ),
        nullable=False,
    )
    order_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey(
            "orders.id",
            name="fk_redemptions_order",
            ondelete="RESTRICT",
            onupdate="CASCADE",
        ),
        nullable=False,
    )
    discount_amount: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), nullable=False)
    redeemed_at: Mapped[datetime] = mapped_column(
        DATETIME,
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )

    promotion: Mapped[Promotion] = relationship(back_populates="promo_redemptions")
    order: Mapped[Order] = relationship(back_populates="promo_redemption")

    __table_args__ = (
        UniqueConstraint("order_id", name="uq_redemptions_order"),
        Index("idx_redemptions_promotion", "promotion_id"),
        CheckConstraint(
            "discount_amount >= 0",
            name="chk_redemptions_amount",
        ),
        {"mysql_engine": "InnoDB"},
    )
