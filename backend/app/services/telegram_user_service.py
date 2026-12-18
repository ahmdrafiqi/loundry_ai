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


def list_telegram_users(db: Session) -> list[TelegramUser]:
    return db.scalars(select(TelegramUser).order_by(TelegramUser.id)).all()


def register_telegram_user(
    db: Session,
    *,
    telegram_id: int,
    full_name: str,
    username: str | None = None,
) -> TelegramUser:
    """Allow a Telegram account to use the bot, reactivating it if known."""
    user = db.scalar(
        select(TelegramUser).where(TelegramUser.telegram_id == telegram_id)
    )
    if user is None:
        user = TelegramUser(telegram_id=telegram_id)
        db.add(user)
    user.full_name = full_name
    if username is not None:
        user.username = username
    user.is_active = True
    db.commit()
    db.refresh(user)
    return user


def deactivate_telegram_user(db: Session, telegram_id: int) -> bool:
    user = get_active_telegram_user(db, telegram_id)
    if user is None:
        return False
    user.is_active = False
    db.commit()
    return True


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
