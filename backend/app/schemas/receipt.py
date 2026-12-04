from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import Field

from app.schemas.base import EntityId, ORMResponse, Schema


class ReceiptCreate(Schema):
    order_id: EntityId
    receipt_number: str = Field(max_length=30)
    pdf_path: str = Field(max_length=255)
    generated_at: datetime | None = None


class ReceiptUpdate(Schema):
    receipt_number: str = Field(default=None, max_length=30)
    pdf_path: str = Field(default=None, max_length=255)


class ReceiptResponse(ORMResponse):
    id: EntityId
    order_id: EntityId
    receipt_number: str
    pdf_path: str
    generated_at: datetime


class ReceiptCustomerSummary(ORMResponse):
    id: EntityId
    name: str
    phone: str | None


class ReceiptOrderSummary(ORMResponse):
    id: EntityId
    order_code: str
    order_date: datetime
    subtotal: Decimal
    discount_amount: Decimal
    total_amount: Decimal
    status: Literal[
        "Menunggu",
        "Diproses",
        "Siap Diambil",
        "Selesai",
        "Dibatalkan",
    ]
    customer: ReceiptCustomerSummary


class ReceiptWithOrderResponse(ReceiptResponse):
    order: ReceiptOrderSummary
