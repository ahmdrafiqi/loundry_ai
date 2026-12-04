from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator

from app.schemas.base import EntityId, Money, ORMResponse, PositiveMoney, Schema


DiscountType = Literal["PERCENTAGE", "FIXED"]
PromotionName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
]
PromotionCode = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=30),
]


class PromotionCreate(Schema):
    promo_name: PromotionName
    promo_code: PromotionCode
    description: str | None = None
    discount_type: DiscountType
    discount_value: PositiveMoney
    minimum_transaction: Money = Decimal("0")
    maximum_discount: PositiveMoney | None = None
    start_date: datetime
    end_date: datetime
    usage_limit: int | None = Field(default=None, gt=0)
    is_active: bool = True
    service_ids: list[EntityId] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_promotion_constraints(self) -> PromotionCreate:
        if self.end_date <= self.start_date:
            raise ValueError("end_date must be later than start_date")
        if self.discount_type == "PERCENTAGE" and self.discount_value > 100:
            raise ValueError("percentage discount_value cannot exceed 100")
        if len(self.service_ids) != len(set(self.service_ids)):
            raise ValueError("service_ids must not contain duplicates")
        return self


class PromotionUpdate(Schema):
    promo_name: PromotionName = None
    promo_code: PromotionCode = None
    description: str | None = None
    discount_type: DiscountType = None
    discount_value: PositiveMoney = None
    minimum_transaction: Money = None
    maximum_discount: PositiveMoney | None = None
    start_date: datetime = None
    end_date: datetime = None
    usage_limit: int | None = Field(default=None, gt=0)
    is_active: bool = None
    service_ids: list[EntityId] = None

    @model_validator(mode="after")
    def validate_unique_service_ids(self) -> PromotionUpdate:
        if self.service_ids is not None and len(self.service_ids) != len(
            set(self.service_ids)
        ):
            raise ValueError("service_ids must not contain duplicates")
        return self


class PromotionResponse(ORMResponse):
    id: EntityId
    admin_id: EntityId
    promo_name: str
    promo_code: str
    description: str | None
    discount_type: DiscountType
    discount_value: PositiveMoney
    minimum_transaction: Money
    maximum_discount: PositiveMoney | None
    start_date: datetime
    end_date: datetime
    usage_limit: int | None
    is_active: bool
    created_at: datetime


class PromotionServiceSummary(ORMResponse):
    id: EntityId
    service_name: str
    price: Money
    unit: str
    is_active: bool


class PromotionWithServicesResponse(PromotionResponse):
    services: list[PromotionServiceSummary]


class PromotionValidationRequest(Schema):
    promotion_id: EntityId
    order_id: EntityId


class PromotionDiscountPreview(Schema):
    discount_type: DiscountType
    discount_value: PositiveMoney
    eligible_subtotal: Money
    maximum_discount: PositiveMoney | None
    discount_amount: Money


class PromotionValidationResponse(Schema):
    valid: bool
    reason: str | None
    promotion_id: EntityId
    order_id: EntityId
    discount_preview: PromotionDiscountPreview | None
