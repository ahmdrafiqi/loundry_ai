"""Shared result type and Indonesian formatting for Telegram replies."""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from sqlalchemy.orm import Session

from app.models import Payment
from app.services.errors import ResourceNotFound
from app.services.payment_service import get_order_payment_history


@dataclass
class OperationOutcome:
    text: str
    document_path: Path | None = None


# The promotion service also serves the English REST API, so its reasons are
# translated only where they are shown in chat.
_PROMOTION_MESSAGES = {
    "Promotion is inactive": "Promosi sedang tidak aktif.",
    "Order date is outside the promotion period": (
        "Tanggal pesanan di luar periode promosi."
    ),
    "Order subtotal does not meet the minimum transaction": (
        "Subtotal pesanan belum mencapai minimum transaksi."
    ),
    "Order already has a promotion redemption": (
        "Pesanan sudah memakai promosi."
    ),
    "Promotion usage limit has been reached": "Kuota promosi sudah habis.",
    "Order has no service eligible for this promotion": (
        "Tidak ada layanan pada pesanan yang berlaku untuk promosi ini."
    ),
    "Promotions cannot be applied to completed or cancelled orders": (
        "Promosi tidak dapat dipakai untuk pesanan selesai atau dibatalkan."
    ),
    "Successful payments already exceed the discounted total": (
        "Pembayaran yang sudah masuk melebihi total setelah diskon."
    ),
}


def promotion_message(reason: str | None) -> str:
    return _PROMOTION_MESSAGES.get(
        reason or "", reason or "Promosi tidak memenuhi syarat."
    )


def format_money(amount: Decimal) -> str:
    rounded = amount.quantize(Decimal("0.01"))
    sign = "-" if rounded < 0 else ""
    whole, fraction = f"{abs(rounded):,.2f}".split(".")
    return f"{sign}Rp {whole.replace(',', '.')},{fraction}"


def format_quantity(quantity: Decimal) -> str:
    return f"{quantity.normalize():f}"


def format_date(value: date | datetime) -> str:
    return f"{value:%d-%m-%Y}"


def format_discount(discount_type: str, value: Decimal) -> str:
    if discount_type == "PERCENTAGE":
        return f"{format_quantity(value)}%"
    return format_money(value)


def order_balance(
    db: Session,
    order_id: int,
) -> tuple[list[Payment], Decimal, Decimal]:
    """Return an order's payments, successful total, and remaining balance."""
    history = get_order_payment_history(db, order_id)
    if history is None:
        raise ResourceNotFound("Pesanan tidak ditemukan.")
    _, payments, total_paid, remaining = history
    return payments, total_paid, remaining
