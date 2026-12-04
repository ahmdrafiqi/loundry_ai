from datetime import datetime
from decimal import Decimal

from app.schemas.base import EntityId, Money, ORMResponse, Schema
from app.schemas.order import OrderStatus


class PromoRedemptionCreate(Schema):
    promotion_id: EntityId
    order_id: EntityId
    discount_amount: Money
    redeemed_at: datetime | None = None


class PromoRedemptionUpdate(Schema):
    discount_amount: Money = None


class PromoRedemptionResponse(ORMResponse):
    id: EntityId
    promotion_id: EntityId
    order_id: EntityId
    discount_amount: Money
    redeemed_at: datetime


class PromotionRedemptionOrderSummary(ORMResponse):
    id: EntityId
    order_code: str
    order_date: datetime
    subtotal: Decimal
    total_amount: Decimal
    status: OrderStatus


class PromoRedemptionWithOrderResponse(PromoRedemptionResponse):
    order: PromotionRedemptionOrderSummary
