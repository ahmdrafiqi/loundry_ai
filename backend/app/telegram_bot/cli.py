import asyncio
import logging

from pydantic import ValidationError

from app.config.settings import settings
from app.database.session import SessionLocal
from app.telegram_bot.ai_client import AIIntentClient
from app.telegram_bot.assistant import TelegramAssistant
from app.telegram_bot.handler import TelegramUpdate, TelegramUpdateHandler
from app.telegram_bot.state import (
    PollingOffsetStore,
    PollingStateError,
    UpdateDeduplicator,
)
from app.telegram_bot.telegram_api import (
    TelegramApiError,
    TelegramBotClient,
    TelegramPollingConflict,
)


logger = logging.getLogger("laundry.telegram_bot")


async def run_polling() -> None:
    if settings.telegram_bot_token is None:
        raise RuntimeError("Set TELEGRAM_BOT_TOKEN before starting the bot")

    offset_store = PollingOffsetStore(settings.telegram_update_state_file)
    offset = offset_store.load()
    client = TelegramBotClient(settings.telegram_bot_token)
    handler = TelegramUpdateHandler(
        session_factory=SessionLocal,
        assistant=TelegramAssistant(AIIntentClient()),
        client=client,
        deduplicator=UpdateDeduplicator(
            settings.telegram_update_dedup_capacity
        ),
    )
    logger.info("Starting the Telegram polling process")
    try:
        while True:
            try:
                updates = await client.get_updates(
                    offset=offset,
                    timeout=settings.telegram_poll_timeout_seconds,
                )
            except TelegramPollingConflict:
                logger.error(
                    "Telegram polling conflict; stop other bot processes and retry"
                )
                return
            except TelegramApiError:
                logger.error("Telegram polling request failed; retrying shortly")
                await asyncio.sleep(3)
                continue

            for update_payload in updates:
                if not isinstance(update_payload, dict):
                    logger.error("Ignoring a malformed Telegram update")
                    continue
                try:
                    update = TelegramUpdate.model_validate(update_payload)
                except ValidationError:
                    logger.error("Ignoring a malformed Telegram update")
                    update_id = update_payload.get("update_id")
                    if (
                        isinstance(update_id, int)
                        and not isinstance(update_id, bool)
                        and update_id >= 0
                    ):
                        offset = update_id + 1
                        try:
                            offset_store.save(offset)
                        except PollingStateError:
                            logger.error("Could not persist Telegram polling offset")
                            return
                    continue
                try:
                    await handler.handle_update(update_payload)
                except TelegramApiError:
                    logger.error("Telegram reply delivery failed")
                except Exception:
                    logger.exception("Telegram update failed unexpectedly")
                offset = update.update_id + 1
                try:
                    offset_store.save(offset)
                except PollingStateError:
                    logger.error("Could not persist Telegram polling offset")
                    return
    finally:
        await client.close()


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    # httpx logs full request URLs at INFO, which would expose the bot token.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        asyncio.run(run_polling())
    except KeyboardInterrupt:
        logger.info("Telegram polling stopped")


if __name__ == "__main__":
    main()
