from datetime import datetime

from pydantic import Field

from app.schemas.base import EntityId, ORMResponse, Schema


class CustomerCreate(Schema):
    name: str = Field(max_length=150)
    phone: str | None = Field(default=None, max_length=20)
    address: str | None = None


class CustomerUpdate(Schema):
    name: str = Field(default=None, max_length=150)
    phone: str | None = Field(default=None, max_length=20)
    address: str | None = None


class CustomerResponse(ORMResponse):
    id: EntityId
    name: str
    phone: str | None
    address: str | None
    created_at: datetime
    updated_at: datetime
