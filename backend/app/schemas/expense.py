from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import StringConstraints

from app.schemas.base import EntityId, ORMResponse, PositiveMoney, Schema
from app.schemas.expense_category import ExpenseCategoryResponse


ExpenseCode = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=30),
]
ExpenseDescription = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1),
]


class ExpenseCreate(Schema):
    category_id: EntityId
    expense_code: ExpenseCode
    description: ExpenseDescription
    amount: PositiveMoney
    expense_date: datetime | None = None
    notes: str | None = None


class ExpenseUpdate(Schema):
    category_id: EntityId = None
    description: ExpenseDescription = None
    amount: PositiveMoney = None
    expense_date: datetime = None
    notes: str | None = None


class ExpenseResponse(ORMResponse):
    id: EntityId
    category_id: EntityId
    admin_id: EntityId | None
    telegram_user_id: EntityId | None
    expense_code: str
    description: str
    amount: PositiveMoney
    expense_date: datetime
    notes: str | None
    created_at: datetime


class ExpenseWithCategoryResponse(ExpenseResponse):
    category: ExpenseCategoryResponse
