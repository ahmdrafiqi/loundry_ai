from datetime import datetime

from pydantic import EmailStr, Field, SecretStr

from app.schemas.base import EntityId, ORMResponse, Schema


class AdminCreate(Schema):
    name: str = Field(max_length=100)
    email: EmailStr = Field(max_length=150)
    password: SecretStr = Field(max_length=255)
    is_active: bool = True


class AdminUpdate(Schema):
    name: str = Field(default=None, max_length=100)
    email: EmailStr = Field(default=None, max_length=150)
    password: SecretStr = Field(default=None, max_length=255)
    is_active: bool = None


class AdminResponse(ORMResponse):
    id: EntityId
    name: str
    email: EmailStr
    is_active: bool
    created_at: datetime
    updated_at: datetime
