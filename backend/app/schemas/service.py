from datetime import datetime

from pydantic import Field

from app.schemas.base import EntityId, Money, ORMResponse, Schema


class ServiceCreate(Schema):
    service_name: str = Field(max_length=100)
    price: Money
    unit: str = Field(default="kg", max_length=20)
    estimated_days: int = Field(default=1, ge=0)
    is_active: bool = True


class ServiceUpdate(Schema):
    service_name: str = Field(default=None, max_length=100)
    price: Money = None
    unit: str = Field(default=None, max_length=20)
    estimated_days: int = Field(default=None, ge=0)
    is_active: bool = None


class ServiceResponse(ORMResponse):
    id: EntityId
    service_name: str
    price: Money
    unit: str
    estimated_days: int
    is_active: bool
    created_at: datetime
    updated_at: datetime
