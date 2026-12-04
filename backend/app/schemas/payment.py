from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal, get_args

from pydantic import Field, StringConstraints

from app.schemas.base import EntityId, ORMResponse, PositiveMoney, Schema


PaymentStatus = Literal["BERHASIL", "MENUNGGU", "GAGAL", "DIBATALKAN"]
PAYMENT_STATUS_VALUES = get_args(PaymentStatus)
PAYMENT_DEFAULT_STATUS = "BERHASIL"
PaymentMethod = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=30),
]


class PaymentRecordCreate(Schema):
    amount: PositiveMoney
    payment_method: PaymentMethod = "CASH"
    notes: str | None = None


class PaymentStatusUpdate(Schema):
    payment_status: PaymentStatus


class PaymentCreate(Schema):
    order_id: EntityId
    amount: PositiveMoney
    payment_method: str = Field(default="CASH", max_length=30)
    payment_status: PaymentStatus = "BERHASIL"
    payment_date: datetime | None = None
    notes: str | None = None


class PaymentUpdate(Schema):
    payment_method: str = Field(default=None, max_length=30)
    payment_status: PaymentStatus = None
    notes: str | None = None


class PaymentResponse(ORMResponse):
    id: EntityId
    order_id: EntityId
    amount: PositiveMoney
    payment_method: str
    payment_status: PaymentStatus
    payment_date: datetime
    notes: str | None
    created_at: datetime


class PaymentOrderSummary(ORMResponse):
    id: EntityId
    order_code: str
    status: str
    total_amount: Decimal


class PaymentWithOrderResponse(PaymentResponse):
    order: PaymentOrderSummary


class OrderPaymentHistoryResponse(Schema):
    order: PaymentOrderSummary
    payments: list[PaymentResponse]
    total_paid: Decimal
    remaining_balance: Decimal
