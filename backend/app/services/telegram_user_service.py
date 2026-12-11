from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models import ChatLog, TelegramUser


class ChatLogPersistenceError(Exception):
    """Raised when an authorized Telegram exchange cannot be logged."""


def get_active_telegram_user(
    db: Session,
    telegram_id: int,
) -> TelegramUser | None:
    return db.scalar(
        select(TelegramUser).where(
            TelegramUser.telegram_id == telegram_id,
            TelegramUser.is_active.is_(True),
        )
    )


def record_telegram_exchange(
    db: Session,
    *,
    telegram_user_id: int,
    message: str,
    detected_intent: str | None,
    response: str,
) -> None:
    db.add(
        ChatLog(
            telegram_user_id=telegram_user_id,
            message=message,
            detected_intent=detected_intent,
            ai_response=response,
        )
    )
    try:
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise ChatLogPersistenceError(
            "Telegram conversation could not be recorded"
        ) from exc
