import logging
from collections.abc import Callable

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.orm import Session

from app.telegram_bot.assistant import AssistantReply, TelegramAssistant
from app.telegram_bot.state import UpdateDeduplicator
from app.telegram_bot.telegram_api import TelegramBotClient


logger = logging.getLogger("laundry.telegram_bot")


class TelegramPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")


class TelegramActor(TelegramPayload):
    id: int = Field(gt=0)


class TelegramChat(TelegramPayload):
    id: int
    type: str


class TelegramMessage(TelegramPayload):
    chat: TelegramChat
    from_user: TelegramActor = Field(alias="from")
    text: str | None = None


class TelegramUpdate(TelegramPayload):
    update_id: int = Field(ge=0)
    message: TelegramMessage | None = None


class TelegramUpdateHandler:
    def __init__(
        self,
        *,
        session_factory: Callable[[], Session],
        assistant: TelegramAssistant,
        client: TelegramBotClient,
        deduplicator: UpdateDeduplicator,
    ) -> None:
        self.session_factory = session_factory
        self.assistant = assistant
        self.client = client
        self.deduplicator = deduplicator

    async def handle_update(self, payload: dict) -> bool:
        try:
            update = TelegramUpdate.model_validate(payload)
        except ValidationError:
            return False
        if not self.deduplicator.remember(update.update_id):
            return False
        if update.message is None:
            return True

        message = update.message
        try:
            with self.session_factory() as db:
                reply = await self.assistant.handle_message(
                    db,
                    telegram_id=message.from_user.id,
                    update_id=update.update_id,
                    text=message.text,
                    chat_type=message.chat.type,
                )
        except Exception:
            # One failing message must not stop the bot for everyone else.
            logger.exception("Telegram update could not be processed")
            reply = AssistantReply(
                "Terjadi gangguan sistem. Periksa data terakhir sebelum "
                "mengulang permintaan."
            )

        if reply.document_path is not None:
            if len(reply.text) <= 1024:
                await self.client.send_document(
                    message.chat.id,
                    reply.document_path,
                    caption=reply.text,
                )
            else:
                await self.client.send_message(message.chat.id, reply.text)
                await self.client.send_document(
                    message.chat.id,
                    reply.document_path,
                )
        else:
            await self.client.send_message(message.chat.id, reply.text)
        return True
