from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


IntentName = Literal[
    "unknown",
    "create_customer",
    "search_customer",
    "get_customer",
    "list_services",
    "search_service",
    "create_order",
    "search_order",
    "get_order",
    "update_order_status",
    "create_payment",
    "get_payment_history",
    "get_order_balance",
    "create_expense",
    "get_expenses",
    "list_promotions",
    "validate_promotion",
    "generate_receipt",
    "get_receipt",
    "get_income_summary",
    "get_expense_summary",
    "get_profit_summary",
]


EntityId = Annotated[int, Field(gt=0, le=18_446_744_073_709_551_615)]

OrderStatus = Literal[
    "Menunggu",
    "Diproses",
    "Siap Diambil",
    "Selesai",
    "Dibatalkan",
]


class OrderLineIntentEntity(BaseModel):
    model_config = ConfigDict(extra="forbid")

    service_id: EntityId | None = None
    service_name: str | None = Field(default=None, max_length=100)
    quantity: Decimal | None = None
    description: str | None = None


class IntentEntities(BaseModel):
    model_config = ConfigDict(extra="forbid")

    customer_id: EntityId | None = None
    customer_name: str | None = Field(default=None, max_length=150)
    phone: str | None = Field(default=None, max_length=20)
    address: str | None = None
    query: str | None = Field(default=None, max_length=200)

    service_id: EntityId | None = None
    service_name: str | None = Field(default=None, max_length=100)
    items: list[OrderLineIntentEntity] | None = None

    order_id: EntityId | None = None
    order_code: str | None = Field(default=None, max_length=30)
    status: OrderStatus | None = None
    estimated_completion: datetime | None = None

    amount: Decimal | None = None
    payment_method: str | None = Field(default=None, max_length=30)
    notes: str | None = None

    category_id: EntityId | None = None
    category_name: str | None = Field(default=None, max_length=100)
    description: str | None = None
    expense_date: datetime | None = None
    amount_min: Decimal | None = None
    amount_max: Decimal | None = None
    date_from: datetime | None = None
    date_to: datetime | None = None

    is_active: bool | None = None
    promotion_id: EntityId | None = None
    promo_code: str | None = Field(default=None, max_length=30)

    receipt_id: EntityId | None = None
    receipt_number: str | None = Field(default=None, max_length=30)


class IntentResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent: IntentName
    entities: IntentEntities = Field(default_factory=IntentEntities)
    missing_fields: list[str] = Field(default_factory=list)
    requires_confirmation: bool = True


class IntentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=1,
            max_length=4000,
        ),
    ]
