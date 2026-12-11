import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Protocol

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.config.settings import settings
from app.schemas.telegram_intent import (
    IntentEntities,
    IntentName,
    TelegramIntentResult,
)
from app.services.errors import (
    InvalidResourceData,
    ResourceConflict,
    ResourceNotFound,
)
from app.services.telegram_operations import (
    AmbiguousEntity,
    OperationInputError,
    OperationOutcome,
    MUTATING_INTENTS,
    execute_mutation,
    execute_read,
    prepare_mutation,
)
from app.services.telegram_user_service import (
    ChatLogPersistenceError,
    get_active_telegram_user,
    record_telegram_exchange,
)
from app.telegram_bot.ai_client import AIIntentResponseError, AIIntentServiceError
from app.telegram_bot.state import (
    ConversationState,
    PendingClarification,
    PendingConfirmation,
)


_YES = {"ya", "iya", "yes", "setuju", "oke", "ok"}
_NO = {"tidak", "enggak", "nggak", "batal", "cancel", "no"}
_SECRET_PATTERNS = (
    re.compile(r"\b\d{6,}:[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\bBearer\s+[A-Za-z0-9._~+/-]+=*", re.IGNORECASE),
    re.compile(
        r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"
    ),
    re.compile(
        r"\b(password|passwd|secret|bot[_ -]?token|api[_ -]?key|"
        r"access[_ -]?token|jwt)\s*[:=]\s*([^\s,;]+)",
        re.IGNORECASE,
    ),
)


@dataclass
class AssistantReply:
    text: str
    document_path: Path | None = None


class IntentClassifier(Protocol):
    async def classify(self, message: str) -> TelegramIntentResult:
        ...


def redact_sensitive_text(value: str) -> str:
    sanitized = value
    for pattern in _SECRET_PATTERNS:
        sanitized = pattern.sub("[REDACTED]", sanitized)
    return sanitized


def _missing_fields(
    intent: IntentName,
    entities: IntentEntities,
) -> list[str]:
    missing: list[str] = []
    if intent == "create_customer" and not entities.customer_name:
        missing.append("nama pelanggan")
    elif intent == "search_customer" and not (
        entities.query or entities.customer_name
    ):
        missing.append("nama atau kata kunci pelanggan")
    elif intent == "get_customer" and not (
        entities.customer_id
        or entities.customer_name
        or entities.query
    ):
        missing.append("ID atau nama pelanggan")
    elif intent == "search_service" and not (
        entities.query or entities.service_name
    ):
        missing.append("nama layanan")
    elif intent in {"search_order", "get_order"} and not (
        entities.order_id or entities.order_code or entities.query
    ):
        missing.append("ID atau kode pesanan")
    elif intent in {
        "update_order_status",
        "create_payment",
        "get_payment_history",
        "get_order_balance",
    } and not (
        entities.order_id or entities.order_code or entities.query
    ):
        missing.append("ID atau kode pesanan")

    if intent == "create_order":
        if not (
            entities.customer_id
            or entities.customer_name
            or entities.query
        ):
            missing.append("pelanggan")
        if not entities.items:
            missing.append("minimal satu layanan dan kuantitas")
        else:
            for index, item in enumerate(entities.items, start=1):
                if not (item.service_id or item.service_name):
                    missing.append(f"nama layanan untuk item {index}")
                if item.quantity is None:
                    missing.append(f"kuantitas untuk item {index}")

    if intent == "update_order_status" and entities.status is None:
        missing.append("status pesanan baru")
    if intent == "create_payment" and entities.amount is None:
        missing.append("nominal pembayaran")
    if intent == "create_expense":
        if not (entities.category_id or entities.category_name):
            missing.append("kategori pengeluaran")
        if entities.amount is None:
            missing.append("nominal pengeluaran")
        if not entities.description:
            missing.append("deskripsi pengeluaran")
    if intent == "validate_promotion":
        if not (entities.promotion_id or entities.promo_code):
            missing.append("kode atau ID promosi")
        if not (entities.order_id or entities.order_code or entities.query):
            missing.append("ID atau kode pesanan")
    if intent == "generate_receipt" and not (
        entities.order_id or entities.order_code or entities.query
    ):
        missing.append("ID atau kode pesanan")
    if intent == "get_receipt" and not (
        entities.receipt_id
        or entities.receipt_number
        or entities.order_code
        or entities.query
    ):
        missing.append("ID/nomor receipt atau kode pesanan")
    return missing


class TelegramAssistant:
    def __init__(
        self,
        intent_client: IntentClassifier,
        *,
        state: ConversationState | None = None,
        clock: Callable[[], float] = time.monotonic,
        confirmation_ttl_seconds: int | None = None,
        max_message_length: int | None = None,
    ) -> None:
        self.intent_client = intent_client
        self.state = state or ConversationState()
        self.clock = clock
        self.confirmation_ttl_seconds = (
            confirmation_ttl_seconds
            if confirmation_ttl_seconds is not None
            else settings.telegram_confirmation_ttl_seconds
        )
        self.max_message_length = (
            max_message_length
            if max_message_length is not None
            else settings.telegram_max_message_length
        )

    async def handle_message(
        self,
        db: Session,
        *,
        telegram_id: int,
        update_id: int | None = None,
        text: str | None,
        chat_type: str,
    ) -> AssistantReply:
        telegram_user = get_active_telegram_user(db, telegram_id)
        if telegram_user is None:
            return AssistantReply("Akses tidak diizinkan.")
        database_user_id = telegram_user.id
        db.rollback()

        if chat_type != "private":
            return self._finish(
                db,
                database_user_id,
                "",
                None,
                "Untuk keamanan, bot hanya menerima pesan pribadi.",
            )

        if text is None:
            return self._finish(
                db,
                database_user_id,
                "",
                None,
                "Kirim permintaan dalam bentuk teks.",
            )

        safe_text = redact_sensitive_text(text).strip()
        if len(safe_text) > self.max_message_length:
            return self._finish(
                db,
                database_user_id,
                safe_text[: self.max_message_length],
                None,
                f"Pesan terlalu panjang. Batasnya {self.max_message_length} karakter.",
            )
        if not safe_text:
            return self._finish(
                db,
                database_user_id,
                "",
                None,
                "Pesan kosong. Silakan kirim permintaan teks.",
            )

        confirmation = self.state.confirmations.get(telegram_id)
        if confirmation is not None:
            if confirmation.telegram_id != telegram_id:
                self.state.confirmations.pop(telegram_id, None)
                return self._finish(
                    db,
                    database_user_id,
                    safe_text,
                    confirmation.intent,
                    "Konfirmasi tidak terkait dengan pengguna ini.",
                )
            if confirmation.expires_at <= self.clock():
                self.state.confirmations.pop(telegram_id, None)
                if safe_text.casefold() in _YES | _NO:
                    return self._finish(
                        db,
                        database_user_id,
                        safe_text,
                        confirmation.intent,
                        "Konfirmasi sudah kedaluwarsa. Kirim ulang permintaan "
                        "untuk membuat preview baru.",
                    )
            elif safe_text.casefold() in _YES:
                self.state.confirmations.pop(telegram_id, None)
                return await self._confirm(
                    db,
                    database_user_id,
                    telegram_id,
                    safe_text,
                    confirmation,
                    update_id,
                )
            elif safe_text.casefold() in _NO:
                self.state.confirmations.pop(telegram_id, None)
                return self._finish(
                    db,
                    database_user_id,
                    safe_text,
                    confirmation.intent,
                    "Tindakan dibatalkan; tidak ada perubahan data.",
                )
            else:
                return self._finish(
                    db,
                    database_user_id,
                    safe_text,
                    confirmation.intent,
                    "Ada tindakan yang menunggu konfirmasi. Jawab Ya atau Tidak.",
                )

        clarification = self.state.clarifications.get(telegram_id)
        if clarification is not None:
            if clarification.expires_at <= self.clock():
                self.state.clarifications.pop(telegram_id, None)
                if safe_text.casefold() in _YES | _NO:
                    return self._finish(
                        db,
                        database_user_id,
                        safe_text,
                        clarification.intent,
                        "Waktu melengkapi permintaan sudah habis. Kirim ulang "
                        "permintaan lengkap.",
                    )
                return self._finish(
                    db,
                    database_user_id,
                    safe_text,
                    clarification.intent,
                    "Waktu melengkapi permintaan sudah habis. Kirim ulang "
                    "permintaan lengkap.",
                )
            if safe_text.casefold() in _NO:
                self.state.clarifications.pop(telegram_id, None)
                return self._finish(
                    db,
                    database_user_id,
                    safe_text,
                    clarification.intent,
                    "Permintaan dibatalkan.",
                )
            clarification.messages.append(safe_text)
            prompt = "\n".join(clarification.messages)
            if len(prompt) > self.max_message_length:
                clarification.messages.pop()
                return self._finish(
                    db,
                    database_user_id,
                    safe_text,
                    clarification.intent,
                    "Gabungan pesan terlalu panjang. Kirim ulang permintaan "
                    "dengan lebih ringkas.",
                )
        else:
            if safe_text.casefold() in _YES | _NO:
                return self._finish(
                    db,
                    database_user_id,
                    safe_text,
                    None,
                    "Tidak ada tindakan yang menunggu konfirmasi.",
                )
            prompt = safe_text

        try:
            result = await self.intent_client.classify(prompt)
        except AIIntentServiceError:
            return self._finish(
                db,
                database_user_id,
                safe_text,
                None,
                "Layanan AI lokal tidak tersedia. Coba lagi setelah layanan "
                "dijalankan.",
            )
        except AIIntentResponseError:
            return self._finish(
                db,
                database_user_id,
                safe_text,
                None,
                "Respons AI tidak valid. Mohon tulis ulang permintaan.",
            )
        except ValidationError:
            return self._finish(
                db,
                database_user_id,
                safe_text,
                None,
                "Entitas dari AI tidak valid. Mohon tulis ulang permintaan.",
            )

        if clarification is not None and result.intent != clarification.intent:
            self.state.clarifications.pop(telegram_id, None)
            return self._finish(
                db,
                database_user_id,
                safe_text,
                result.intent,
                "Konteks permintaan berubah. Kirim ulang permintaan lengkap.",
            )

        intent = result.intent
        if intent in {
            "get_income_summary",
            "get_expense_summary",
            "get_profit_summary",
        }:
            self.state.clarifications.pop(telegram_id, None)
            outcome = execute_read(db, intent=intent, entities=result.entities)
            return self._finish(
                db,
                database_user_id,
                safe_text,
                intent,
                outcome.text,
                outcome.document_path,
            )

        missing = _missing_fields(intent, result.entities)
        if missing:
            self.state.confirmations.pop(telegram_id, None)
            self.state.clarifications[telegram_id] = PendingClarification(
                intent=intent,
                messages=(
                    clarification.messages
                    if clarification is not None
                    else [safe_text]
                ),
                expires_at=self.clock() + self.confirmation_ttl_seconds,
            )
            return self._finish(
                db,
                database_user_id,
                safe_text,
                intent,
                "Saya perlu informasi tambahan: " + ", ".join(missing) + ".",
            )

        self.state.clarifications.pop(telegram_id, None)
        if intent in MUTATING_INTENTS:
            try:
                prepared = prepare_mutation(
                    db,
                    telegram_user_id=database_user_id,
                    intent=intent,
                    entities=result.entities,
                )
            except (
                AmbiguousEntity,
                OperationInputError,
                InvalidResourceData,
                ResourceConflict,
                ResourceNotFound,
                ValidationError,
            ) as exc:
                return self._finish(
                    db,
                    database_user_id,
                    safe_text,
                    intent,
                    str(exc),
                )
            self.state.confirmations[telegram_id] = PendingConfirmation(
                telegram_id=telegram_id,
                created_update_id=update_id,
                intent=intent,
                entities=result.entities,
                action=prepared.action,
                preview=prepared.preview,
                expires_at=self.clock() + self.confirmation_ttl_seconds,
            )
            return self._finish(
                db,
                database_user_id,
                safe_text,
                intent,
                f"{prepared.preview}\n\nKonfirmasi dalam "
                f"{self.confirmation_ttl_seconds} detik: Ya atau Tidak?",
            )

        try:
            outcome = execute_read(
                db,
                intent=intent,
                entities=result.entities,
            )
        except (
            AmbiguousEntity,
            OperationInputError,
            InvalidResourceData,
            ResourceConflict,
            ResourceNotFound,
        ) as exc:
            return self._finish(
                db,
                database_user_id,
                safe_text,
                intent,
                str(exc),
            )
        return self._finish(
            db,
            database_user_id,
            safe_text,
            intent,
            outcome.text,
            outcome.document_path,
        )

    async def _confirm(
        self,
        db: Session,
        database_user_id: int,
        telegram_id: int,
        message: str,
        pending: PendingConfirmation,
        update_id: int | None,
    ) -> AssistantReply:
        if (
            update_id is not None
            and pending.created_update_id is not None
            and update_id <= pending.created_update_id
        ):
            self.state.confirmations[telegram_id] = pending
            return self._finish(
                db,
                database_user_id,
                message,
                pending.intent,
                "Update konfirmasi tidak valid atau sudah diproses.",
            )
        try:
            refreshed = prepare_mutation(
                db,
                telegram_user_id=database_user_id,
                intent=pending.intent,
                entities=pending.entities,
                reserved_action=pending.action,
            )
            if (
                refreshed.preview != pending.preview
                or refreshed.action != pending.action
            ):
                self.state.confirmations[telegram_id] = PendingConfirmation(
                    telegram_id=telegram_id,
                    created_update_id=update_id,
                    intent=pending.intent,
                    entities=pending.entities,
                    action=refreshed.action,
                    preview=refreshed.preview,
                    expires_at=self.clock() + self.confirmation_ttl_seconds,
                )
                return self._finish(
                    db,
                    database_user_id,
                    message,
                    pending.intent,
                    "Data berubah sejak preview dibuat. Periksa preview baru "
                    f"berikut:\n{refreshed.preview}\n\nKonfirmasi kembali: "
                    "Ya atau Tidak?",
                )
            outcome = execute_mutation(
                db,
                telegram_user_id=database_user_id,
                prepared=refreshed,
            )
        except (
            AmbiguousEntity,
            OperationInputError,
            InvalidResourceData,
            ResourceConflict,
            ResourceNotFound,
            ValidationError,
        ) as exc:
            return self._finish(
                db,
                database_user_id,
                message,
                pending.intent,
                f"Tindakan tidak dijalankan: {exc}",
            )
        return self._finish(
            db,
            database_user_id,
            message,
            pending.intent,
            outcome.text,
            outcome.document_path,
        )

    @staticmethod
    def _finish(
        db: Session,
        database_user_id: int,
        message: str,
        intent: str | None,
        response: str,
        document_path: Path | None = None,
    ) -> AssistantReply:
        try:
            record_telegram_exchange(
                db,
                telegram_user_id=database_user_id,
                message=message,
                detected_intent=intent,
                response=response,
            )
        except ChatLogPersistenceError:
            response += "\nRiwayat percakapan gagal disimpan."
        return AssistantReply(response, document_path)
