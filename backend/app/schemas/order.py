from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, model_validator

from app.schemas.base import EntityId, Money, ORMResponse, Schema
from app.schemas.order_detail import OrderDetailInOrderCreate, OrderLineResponse


OrderStatus = Literal[
    "Menunggu",
    "Diproses",
    "Siap Diambil",
    "Selesai",
    "Dibatalkan",
]


class AdminOrderCreate(Schema):
    order_code: str = Field(min_length=1, max_length=30)
    customer_id: EntityId
    estimated_completion: datetime | None = None
    notes: str | None = None
    details: list[OrderDetailInOrderCreate] = Field(min_length=1)


class OrderStatusUpdate(Schema):
    status: OrderStatus


class OrderCustomerSummary(ORMResponse):
    id: EntityId
    name: str
    phone: str | None


class OrderPromotionSummary(ORMResponse):
    id: EntityId
    promo_name: str
    promo_code: str


class OrderPromotionRedemptionResponse(ORMResponse):
    id: EntityId
    promotion_id: EntityId
    discount_amount: Money
    redeemed_at: datetime
    promotion: OrderPromotionSummary


class OrderSummaryResponse(ORMResponse):
    id: EntityId
    order_code: str
    customer_id: EntityId
    order_date: datetime
    estimated_completion: datetime | None
    subtotal: Money
    discount_amount: Money
    total_amount: Money
    status: OrderStatus
    notes: str | None
    customer: OrderCustomerSummary


class OrderWithDetailsResponse(OrderSummaryResponse):
    details: list[OrderLineResponse]
    promo_redemption: OrderPromotionRedemptionResponse | None


class OrderCreate(Schema):
    order_code: str = Field(max_length=30)
    customer_id: EntityId
    admin_id: EntityId | None = None
    telegram_user_id: EntityId | None = None
    estimated_completion: datetime | None = None
    notes: str | None = None
    details: list[OrderDetailInOrderCreate] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_order_source(self) -> OrderCreate:
        if (self.admin_id is None) == (self.telegram_user_id is None):
            raise ValueError("Provide exactly one of admin_id or telegram_user_id")
        return self


class OrderUpdate(Schema):
    estimated_completion: datetime | None = None
    status: OrderStatus = None
    notes: str | None = None


class OrderResponse(ORMResponse):
    id: EntityId
    order_code: str
    customer_id: EntityId
    admin_id: EntityId | None
    telegram_user_id: EntityId | None
    order_date: datetime
    estimated_completion: datetime | None
    subtotal: Money
    discount_amount: Money
    total_amount: Money
    status: OrderStatus
    notes: str | None
    created_at: datetime
    updated_at: datetime
