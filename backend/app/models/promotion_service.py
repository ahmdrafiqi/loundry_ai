from __future__ import annotations

from sqlalchemy import ForeignKey, Index, UniqueConstraint
from sqlalchemy.dialects.mysql import BIGINT
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base


class PromotionService(Base):
    __tablename__ = "promotion_services"

    id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        primary_key=True,
        autoincrement=True,
    )
    promotion_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey(
            "promotions.id",
            name="fk_ps_promotion",
            ondelete="RESTRICT",
            onupdate="CASCADE",
        ),
        nullable=False,
    )
    service_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey(
            "services.id",
            name="fk_ps_service",
            ondelete="RESTRICT",
            onupdate="CASCADE",
        ),
        nullable=False,
    )

    promotion: Mapped[Promotion] = relationship(back_populates="promotion_services")
    service: Mapped[Service] = relationship(back_populates="promotion_services")

    __table_args__ = (
        UniqueConstraint(
            "promotion_id",
            "service_id",
            name="uq_promo_service",
        ),
        Index("idx_ps_service", "service_id"),
        {"mysql_engine": "InnoDB"},
    )
