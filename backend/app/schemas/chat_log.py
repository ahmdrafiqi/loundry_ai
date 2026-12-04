from datetime import datetime

from pydantic import Field

from app.schemas.base import EntityId, ORMResponse, Schema


class ChatLogCreate(Schema):
    telegram_user_id: EntityId
    message: str
    detected_intent: str | None = Field(default=None, max_length=100)
    ai_response: str | None = None


class ChatLogUpdate(Schema):
    detected_intent: str | None = Field(default=None, max_length=100)
    ai_response: str | None = None


class ChatLogResponse(ORMResponse):
    id: EntityId
    telegram_user_id: EntityId
    message: str
    detected_intent: str | None
    ai_response: str | None
    created_at: datetime
