from decimal import Decimal

from pydantic import Field

from app.schemas.base import EntityId, Money, ORMResponse, Quantity, Schema


class OrderDetailInOrderCreate(Schema):
    service_id: EntityId
    quantity: Quantity
    description: str | None = None


class OrderDetailCreate(OrderDetailInOrderCreate):
    order_id: EntityId


class OrderDetailUpdate(Schema):
    quantity: Quantity = None
    description: str | None = None


class OrderDetailResponse(ORMResponse):
    id: EntityId
    order_id: EntityId
    service_id: EntityId
    quantity: Decimal
    unit_price: Money
    subtotal: Money
    description: str | None


class OrderDetailServiceSummary(ORMResponse):
    id: EntityId
    service_name: str
    unit: str


class OrderLineResponse(ORMResponse):
    id: EntityId
    service_id: EntityId
    quantity: Decimal
    unit_price: Money
    subtotal: Money
    description: str | None
    service: OrderDetailServiceSummary
