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
from app.services.telegram_lookup import (
    AmbiguousEntity,
    OperationInputError,
    has_order_reference,
)
from app.services.telegram_mutations import (
    MUTATING_INTENTS,
    execute_mutation,
    prepare_mutation,
)
from app.services.telegram_reads import execute_read
from app.services.telegram_user_service import (
    ChatLogPersistenceError,
    get_active_telegram_user,
    record_telegram_exchange,
)
from app.telegram_bot.ai_client import AIIntentResponseError, AIIntentServiceError
from app.telegram_bot.commands import (
    CANCEL_COMMAND,
    HELP_COMMANDS,
    HELP_TEXT,
    INTENT_COMMANDS,
    parse_command,
)
from app.telegram_bot.state import (
    ConversationState,
    PendingClarification,
    PendingConfirmation,
)


_YES = {"ya", "iya", "yes", "setuju", "oke", "ok"}
_NO = {"tidak", "enggak", "nggak", "batal", "cancel", "no"}
_BUSINESS_ERRORS = (
    AmbiguousEntity,
    OperationInputError,
    InvalidResourceData,
    ResourceConflict,
    ResourceNotFound,
    ValidationError,
)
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


_ORDER_INTENTS = frozenset({
    "update_order_status",
    "create_payment",
    "get_payment_history",
    "get_order_balance",
    "generate_receipt",
    "apply_promotion",
    "validate_promotion",
})
_CUSTOMER_INTENTS = frozenset({
    "get_customer",
    "update_customer",
    "delete_customer",
    "create_order",
})
_PROMOTION_INTENTS = frozenset({
    "update_promotion",
    "apply_promotion",
    "validate_promotion",
})


def _missing_fields(
    intent: IntentName,
    entities: IntentEntities,
) -> list[str]:
    missing: list[str] = []

    def require(present: object, label: str) -> None:
        if not present:
            missing.append(label)

    if intent in _PROMOTION_INTENTS:
        require(entities.promotion_id or entities.promo_code, "kode promosi")
    if intent in _ORDER_INTENTS:
        require(
            has_order_reference(entities),
            "ID pesanan, kode pesanan, atau nama pelanggan",
        )
    if intent in _CUSTOMER_INTENTS:
        require(
            entities.customer_id or entities.customer_name or entities.query,
            "nama atau ID pelanggan",
        )

    if intent == "create_customer":
        require(entities.customer_name, "nama pelanggan")
    elif intent == "update_customer":
        require(
            entities.new_name or entities.phone or entities.address,
            "nama, telepon, atau alamat yang baru",
        )
    elif intent == "create_service":
        require(entities.service_name, "nama layanan")
        require(entities.price is not None, "harga layanan")
    elif intent == "update_service":
        require(entities.service_id or entities.service_name, "nama layanan")
        require(
            entities.new_name
            or entities.unit
            or entities.price is not None
            or entities.estimated_days is not None
            or entities.is_active is not None,
            "perubahan layanan (harga, satuan, estimasi, nama, atau status)",
        )
    elif intent == "create_order":
        require(entities.items, "minimal satu layanan dan kuantitas")
        for index, item in enumerate(entities.items or [], start=1):
            require(
                item.service_id or item.service_name,
                f"nama layanan untuk item {index}",
            )
            require(
                item.quantity is not None, f"kuantitas untuk item {index}"
            )
    elif intent == "update_order_status":
        require(entities.status, "status pesanan baru")
    elif intent == "create_payment":
        require(entities.amount is not None, "nominal pembayaran")
    elif intent == "cancel_payment":
        require(
            entities.payment_id or has_order_reference(entities),
            "ID pembayaran atau pesanannya",
        )
    elif intent == "create_expense":
        require(
            entities.category_id or entities.category_name,
            "kategori pengeluaran",
        )
        require(entities.amount is not None, "nominal pengeluaran")
        require(entities.description, "deskripsi pengeluaran")
    elif intent == "delete_expense":
        require(
            entities.expense_id or entities.expense_code,
            "ID atau kode pengeluaran",
        )
    elif intent == "create_expense_category":
        require(entities.category_name, "nama kategori")
    elif intent == "create_promotion":
        require(entities.promo_code, "kode promosi")
        require(entities.discount_value is not None, "besar diskon")
        require(entities.end_date, "tanggal berakhir promosi")
    elif intent == "update_promotion":
        require(
            entities.is_active is not None
            or entities.end_date
            or entities.usage_limit,
            "perubahan promosi (status aktif, tanggal berakhir, atau kuota)",
        )
    elif intent == "get_receipt":
        require(
            entities.receipt_id
            or entities.receipt_number
            or has_order_reference(entities),
            "nomor nota, pesanan, atau nama pelanggan",
        )
    return missing


_FIELD_LABELS = {
    "amount": "nominal",
    "name": "nama",
    "phone": "telepon",
    "price": "harga",
    "quantity": "kuantitas",
    "unit": "satuan",
}


def _error_text(exc: Exception) -> str:
    if not isinstance(exc, ValidationError):
        return str(exc)
    names = [
        _FIELD_LABELS.get(str(error["loc"][-1]), str(error["loc"][-1]))
        for error in exc.errors()
        if error["loc"]
    ]
    fields = ", ".join(dict.fromkeys(names)) or "isian"
    return f"Data tidak valid pada: {fields}. Periksa lalu kirim ulang."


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
            if chat_type != "private":
                return AssistantReply("Akses tidak diizinkan.")
            return AssistantReply(
                f"Akses tidak diizinkan. ID Telegram Anda: {telegram_id}. "
                "Minta pengelola mendaftarkan ID ini."
            )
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

        command = parse_command(safe_text)
        if command in HELP_COMMANDS:
            return self._finish(
                db, database_user_id, safe_text, None, HELP_TEXT
            )
        if command == CANCEL_COMMAND:
            safe_text = "batal"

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

        command_result = INTENT_COMMANDS.get(command) if command else None
        if command_result is not None:
            # A shortcut is a complete request, so drop any unfinished one.
            self.state.clarifications.pop(telegram_id, None)
            return self._read(
                db, database_user_id, safe_text, command_result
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
                    intent=intent,
                    entities=result.entities,
                )
            except _BUSINESS_ERRORS as exc:
                return self._finish(
                    db,
                    database_user_id,
                    safe_text,
                    intent,
                    _error_text(exc),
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

        return self._read(db, database_user_id, safe_text, result)

    def _read(
        self,
        db: Session,
        database_user_id: int,
        message: str,
        request: TelegramIntentResult,
    ) -> AssistantReply:
        try:
            outcome = execute_read(
                db,
                intent=request.intent,
                entities=request.entities,
            )
        except _BUSINESS_ERRORS as exc:
            return self._finish(
                db,
                database_user_id,
                message,
                request.intent,
                _error_text(exc),
            )
        return self._finish(
            db,
            database_user_id,
            message,
            request.intent,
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
        except _BUSINESS_ERRORS as exc:
            return self._finish(
                db,
                database_user_id,
                message,
                pending.intent,
                f"Tindakan tidak dijalankan: {_error_text(exc)}",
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
