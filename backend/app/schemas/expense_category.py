from typing import Annotated

from pydantic import StringConstraints

from app.schemas.base import EntityId, ORMResponse, Schema


ExpenseCategoryName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
]


class ExpenseCategoryCreate(Schema):
    category_name: ExpenseCategoryName
    description: str | None = None


class ExpenseCategoryUpdate(Schema):
    category_name: ExpenseCategoryName = None
    description: str | None = None


class ExpenseCategoryResponse(ORMResponse):
    id: EntityId
    category_name: str
    description: str | None
