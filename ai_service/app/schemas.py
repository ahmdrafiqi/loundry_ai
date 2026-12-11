from typing import Annotated, Any, Literal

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


class IntentResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent: IntentName
    entities: dict[str, Any] = Field(default_factory=dict)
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
