from datetime import datetime

from pydantic import Field

from app.schemas.base import EntityId, ORMResponse, Schema


class TelegramUserCreate(Schema):
    telegram_id: int
    username: str | None = Field(default=None, max_length=100)
    full_name: str = Field(max_length=150)
    is_active: bool = True


class TelegramUserUpdate(Schema):
    username: str | None = Field(default=None, max_length=100)
    full_name: str = Field(default=None, max_length=150)
    is_active: bool = None


class TelegramUserResponse(ORMResponse):
    id: EntityId
    telegram_id: int
    username: str | None
    full_name: str
    is_active: bool
    created_at: datetime
