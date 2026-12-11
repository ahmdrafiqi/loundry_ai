import secrets
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.models import Customer, ExpenseCategory, Order, Promotion, Service
from app.schemas.customer import CustomerCreate
from app.schemas.expense import ExpenseCreate
from app.schemas.order import AdminOrderCreate, OrderStatus
from app.schemas.order_detail import OrderDetailInOrderCreate
from app.schemas.payment import PaymentRecordCreate
from app.schemas.promotion import PromotionValidationRequest
from app.schemas.telegram_intent import IntentEntities, IntentName
from app.services.customer_service import (
    create_customer,
    get_customer,
    list_customers,
)
from app.services.errors import (
    InvalidResourceData,
    ResourceConflict,
    ResourceNotFound,
)
from app.services.expense_service import (
    create_expense,
    get_expense_category,
    list_expense_categories,
    list_expenses,
)
from app.services.order_service import (
    create_order,
    get_order,
    list_orders,
    update_order_status,
)
from app.services.payment_service import (
    create_payment,
    get_order_payment_history,
)
from app.services.promotion_service import (
    get_promotion,
    list_promotions,
    validate_promotion,
)
from app.services.receipt_service import (
    create_order_receipt,
    get_receipt,
    get_receipt_pdf_path,
    list_receipts,
)
from app.services.service_catalog_service import get_service, list_services
from app.services.telegram_user_service import get_active_telegram_user


MUTATING_INTENTS = frozenset({
    "create_customer",
    "create_order",
    "update_order_status",
    "create_payment",
    "create_expense",
    "generate_receipt",
})


@dataclass
class OperationOutcome:
    text: str
    document_path: Path | None = None


@dataclass
class PreparedMutation:
    intent: IntentName
    entities: IntentEntities
    action: dict[str, Any]
    preview: str


class AmbiguousEntity(Exception):
    """Raised when a name matches multiple records and an ID is needed."""


class OperationInputError(Exception):
    """Raised when business input is invalid before an operation is prepared."""


def _format_money(amount: Decimal) -> str:
    rounded = amount.quantize(Decimal("0.01"))
    sign = "-" if rounded < 0 else ""
    whole, fraction = f"{abs(rounded):,.2f}".split(".")
    return f"{sign}Rp {whole.replace(',', '.')},{fraction}"


def _format_quantity(quantity: Decimal) -> str:
    return f"{quantity.normalize():f}"


def _generate_code(prefix: str) -> str:
    return f"{prefix}-TG-{datetime.now():%Y%m%d}-{secrets.token_hex(4).upper()}"


def _resolve_customer(
    db: Session,
    entities: IntentEntities,
) -> Customer:
    if entities.customer_id is not None:
        customer = get_customer(db, entities.customer_id)
        if customer is None:
            raise ResourceNotFound("Pelanggan tidak ditemukan.")
        return customer

    name = entities.customer_name or entities.query
    if not name:
        raise OperationInputError("Sebutkan nama atau ID pelanggan.")
    customers, _ = list_customers(
        db,
        page=1,
        page_size=10,
        search=name,
    )
    exact_matches = [
        customer
        for customer in customers
        if customer.name.casefold() == name.strip().casefold()
    ]
    if not exact_matches:
        raise ResourceNotFound("Pelanggan tidak ditemukan.")
    if len(exact_matches) > 1:
        options = ", ".join(
            f"{customer.name} (ID {customer.id})" for customer in exact_matches
        )
        raise AmbiguousEntity(
            f"Nama pelanggan cocok dengan beberapa data: {options}. "
            "Kirim ID pelanggan."
        )
    return exact_matches[0]


def _resolve_service(
    db: Session,
    *,
    service_id: int | None,
    service_name: str | None,
) -> Service:
    if service_id is not None:
        service = get_service(db, service_id)
    elif service_name:
        matches, _ = list_services(
            db,
            page=1,
            page_size=10,
            search=service_name,
            is_active=None,
        )
        exact_matches = [
            item
            for item in matches
            if item.service_name.casefold() == service_name.strip().casefold()
        ]
        if len(exact_matches) > 1:
            options = ", ".join(
                f"{item.service_name} (ID {item.id})" for item in exact_matches
            )
            raise AmbiguousEntity(
                f"Nama layanan cocok dengan beberapa data: {options}. "
                "Kirim ID layanan."
            )
        service = exact_matches[0] if exact_matches else None
    else:
        raise OperationInputError("Sebutkan nama atau ID layanan.")

    if service is None:
        raise ResourceNotFound("Layanan tidak ditemukan.")
    if not service.is_active:
        raise ResourceConflict("Layanan tersebut sedang tidak aktif.")
    return service


def _resolve_order(
    db: Session,
    entities: IntentEntities,
) -> Order:
    if entities.order_id is not None:
        order = get_order(db, entities.order_id)
        if order is None:
            raise ResourceNotFound("Pesanan tidak ditemukan.")
        return order

    query = entities.order_code or entities.query
    if not query:
        raise OperationInputError("Sebutkan kode atau ID pesanan.")
    orders, _ = list_orders(
        db,
        page=1,
        page_size=10,
        search=query,
        status=None,
        date_from=None,
        date_to=None,
    )
    exact_matches = [
        order
        for order in orders
        if order.order_code.casefold() == query.strip().casefold()
    ]
    if not exact_matches:
        raise ResourceNotFound("Pesanan tidak ditemukan.")
    if len(exact_matches) > 1:
        raise AmbiguousEntity(
            "Kode pesanan tidak unik; kirim ID pesanan untuk memperjelas."
        )
    return get_order(db, exact_matches[0].id) or exact_matches[0]


def _resolve_category(
    db: Session,
    entities: IntentEntities,
) -> ExpenseCategory:
    if entities.category_id is not None:
        category = get_expense_category(db, entities.category_id)
        if category is None:
            raise ResourceNotFound("Kategori pengeluaran tidak ditemukan.")
        return category

    name = entities.category_name
    if not name:
        raise OperationInputError("Sebutkan kategori pengeluaran.")
    categories, _ = list_expense_categories(
        db,
        page=1,
        page_size=100,
        search=name,
    )
    exact_matches = [
        category
        for category in categories
        if category.category_name.casefold() == name.strip().casefold()
    ]
    if not exact_matches:
        raise ResourceNotFound("Kategori pengeluaran tidak ditemukan.")
    if len(exact_matches) > 1:
        raise AmbiguousEntity(
            "Kategori tidak unik; kirim ID kategori untuk memperjelas."
        )
    return exact_matches[0]


def _resolve_promotion(
    db: Session,
    entities: IntentEntities,
) -> Promotion:
    if entities.promotion_id is not None:
        promotion = get_promotion(db, entities.promotion_id)
        if promotion is None:
            raise ResourceNotFound("Promosi tidak ditemukan.")
        return promotion

    if not entities.promo_code:
        raise OperationInputError("Sebutkan kode atau ID promosi.")
    promotions, _ = list_promotions(
        db,
        page=1,
        page_size=10,
        search=entities.promo_code,
        is_active=None,
        date_from=None,
        date_to=None,
    )
    matches = [
        promotion
        for promotion in promotions
        if promotion.promo_code.casefold()
        == entities.promo_code.strip().casefold()
    ]
    if not matches:
        raise ResourceNotFound("Promosi tidak ditemukan.")
    if len(matches) > 1:
        raise AmbiguousEntity("Kode promosi tidak unik.")
    return matches[0]


def _require_positive_amount(value: Decimal | None) -> Decimal:
    if value is None:
        raise OperationInputError("Sebutkan nominal transaksi.")
    if not value.is_finite() or value <= 0:
        raise InvalidResourceData("Nominal harus lebih besar dari nol.")
    return value


def prepare_mutation(
    db: Session,
    *,
    telegram_user_id: int,
    intent: IntentName,
    entities: IntentEntities,
    reserved_action: dict[str, Any] | None = None,
) -> PreparedMutation:
    reserved_action = reserved_action or {}

    if intent == "create_customer":
        if not entities.customer_name:
            raise OperationInputError("Sebutkan nama pelanggan.")
        payload = CustomerCreate(
            name=entities.customer_name.strip(),
            phone=entities.phone,
            address=entities.address,
        )
        action = payload.model_dump()
        preview = (
            "Pelanggan yang akan dibuat:\n"
            f"Nama: {payload.name}\n"
            f"Telepon: {payload.phone or '-'}"
        )
        return PreparedMutation(intent, entities, action, preview)

    if intent == "create_order":
        customer = _resolve_customer(db, entities)
        if not entities.items:
            raise OperationInputError("Tambahkan minimal satu layanan.")
        order_code = reserved_action.get("order_code") or _generate_code("ORD")
        items = []
        preview_lines = [
            "Pesanan yang akan dibuat:",
            f"Kode pesanan: {order_code}",
            f"Pelanggan: {customer.name} (ID {customer.id})",
        ]
        for item in entities.items:
            if item.quantity is None:
                raise OperationInputError("Sebutkan kuantitas setiap layanan.")
            if not item.quantity.is_finite() or item.quantity <= 0:
                raise InvalidResourceData(
                    "Kuantitas layanan harus lebih besar dari nol."
                )
            service = _resolve_service(
                db,
                service_id=item.service_id,
                service_name=item.service_name,
            )
            quantity = format(item.quantity, "f")
            items.append(
                {
                    "service_id": service.id,
                    "quantity": quantity,
                    "description": item.description,
                }
            )
            preview_lines.append(
                f"- {service.service_name}: {quantity} {service.unit}; "
                f"harga satuan {_format_money(service.price)}"
            )
        preview_lines.append(
            "Total akhir dihitung backend dari harga layanan saat disimpan."
        )
        action = {
            "order_code": order_code,
            "customer_id": customer.id,
            "estimated_completion": (
                entities.estimated_completion.isoformat()
                if entities.estimated_completion
                else None
            ),
            "notes": entities.notes,
            "items": items,
        }
        return PreparedMutation(
            intent,
            entities,
            action,
            "\n".join(preview_lines),
        )

    if intent == "update_order_status":
        order = _resolve_order(db, entities)
        if entities.status is None:
            raise OperationInputError("Sebutkan status pesanan yang baru.")
        action = {
            "order_id": order.id,
            "order_code": order.order_code,
            "current_status": order.status,
            "new_status": entities.status,
        }
        preview = (
            f"Status pesanan {order.order_code} akan diubah "
            f"dari {order.status} menjadi {entities.status}."
        )
        return PreparedMutation(intent, entities, action, preview)

    if intent == "create_payment":
        order = _resolve_order(db, entities)
        if order.status in {"Selesai", "Dibatalkan"}:
            raise ResourceConflict(
                "Pembayaran tidak diterima untuk pesanan selesai atau dibatalkan."
            )
        amount = _require_positive_amount(entities.amount)
        history = get_order_payment_history(db, order.id)
        if history is None:
            raise ResourceNotFound("Pesanan tidak ditemukan.")
        _, _, total_paid, remaining = history
        if amount > remaining:
            raise ResourceConflict(
                f"Nominal melebihi sisa tagihan {_format_money(remaining)}."
            )
        method = (entities.payment_method or "CASH").strip().upper()
        action = {
            "order_id": order.id,
            "order_code": order.order_code,
            "amount": str(amount),
            "payment_method": method,
            "notes": entities.notes,
            "remaining_before": str(remaining),
        }
        preview = (
            f"Pembayaran yang akan dicatat:\nPesanan: {order.order_code}\n"
            f"Nominal: {_format_money(amount)}\nMetode: {method}\n"
            f"Sisa tagihan saat ini: {_format_money(remaining)}"
        )
        return PreparedMutation(intent, entities, action, preview)

    if intent == "create_expense":
        category = _resolve_category(db, entities)
        amount = _require_positive_amount(entities.amount)
        if not entities.description or not entities.description.strip():
            raise OperationInputError("Sebutkan deskripsi pengeluaran.")
        expense_code = reserved_action.get("expense_code") or _generate_code("EXP")
        action = {
            "category_id": category.id,
            "category_name": category.category_name,
            "expense_code": expense_code,
            "description": entities.description.strip(),
            "amount": str(amount),
            "expense_date": (
                entities.expense_date.isoformat()
                if entities.expense_date
                else None
            ),
            "notes": entities.notes,
        }
        preview = (
            "Pengeluaran yang akan dicatat:\n"
            f"Kategori: {category.category_name}\n"
            f"Deskripsi: {action['description']}\n"
            f"Nominal: {_format_money(amount)}\n"
            f"Kode: {expense_code}"
        )
        return PreparedMutation(intent, entities, action, preview)

    if intent == "generate_receipt":
        order = _resolve_order(db, entities)
        existing, total = list_receipts(
            db,
            page=1,
            page_size=1,
            search=order.order_code,
            date_from=None,
            date_to=None,
        )
        if total or existing:
            raise ResourceConflict(
                f"Pesanan {order.order_code} sudah memiliki receipt."
            )
        action = {
            "order_id": order.id,
            "order_code": order.order_code,
            "total_amount": str(order.total_amount),
        }
        preview = (
            f"Receipt PDF akan dibuat untuk pesanan {order.order_code}.\n"
            f"Total tagihan tersimpan: {_format_money(order.total_amount)}."
        )
        return PreparedMutation(intent, entities, action, preview)

    raise OperationInputError("Intent ini bukan tindakan yang memerlukan konfirmasi.")


def execute_mutation(
    db: Session,
    *,
    telegram_user_id: int,
    prepared: PreparedMutation,
) -> OperationOutcome:
    action = prepared.action
    intent = prepared.intent

    if intent == "create_customer":
        customer = create_customer(
            db,
            CustomerCreate.model_validate(action),
        )
        return OperationOutcome(
            f"Pelanggan berhasil dibuat: {customer.name} (ID {customer.id})."
        )

    if intent == "create_order":
        payload = AdminOrderCreate(
            order_code=action["order_code"],
            customer_id=action["customer_id"],
            estimated_completion=action["estimated_completion"],
            notes=action["notes"],
            details=[
                OrderDetailInOrderCreate.model_validate(item)
                for item in action["items"]
            ],
        )
        order = create_order(
            db,
            payload,
            admin_id=None,
            telegram_user_id=telegram_user_id,
        )
        return OperationOutcome(
            f"Pesanan berhasil dibuat. Kode: {order.order_code}; "
            f"total backend: {_format_money(order.total_amount)}."
        )

    if intent == "update_order_status":
        order = update_order_status(
            db,
            action["order_id"],
            action["new_status"],
        )
        if order is None:
            raise ResourceNotFound("Pesanan tidak ditemukan.")
        return OperationOutcome(
            f"Status pesanan {order.order_code} berhasil diubah "
            f"menjadi {order.status}."
        )

    if intent == "create_payment":
        payload = PaymentRecordCreate(
            amount=action["amount"],
            payment_method=action["payment_method"],
            notes=action["notes"],
        )
        payment = create_payment(db, action["order_id"], payload)
        return OperationOutcome(
            f"Pembayaran berhasil dicatat untuk {action['order_code']}: "
            f"{_format_money(payment.amount)} ({payment.payment_status})."
        )

    if intent == "create_expense":
        payload = ExpenseCreate(
            category_id=action["category_id"],
            expense_code=action["expense_code"],
            description=action["description"],
            amount=action["amount"],
            expense_date=action["expense_date"],
            notes=action["notes"],
        )
        expense = create_expense(
            db,
            payload,
            admin_id=None,
            telegram_user_id=telegram_user_id,
        )
        return OperationOutcome(
            f"Pengeluaran berhasil dicatat: {expense.expense_code}; "
            f"{_format_money(expense.amount)}."
        )

    if intent == "generate_receipt":
        receipt = create_order_receipt(db, action["order_id"])
        receipt_and_path = get_receipt_pdf_path(db, receipt.id)
        if receipt_and_path is None:
            raise ResourceNotFound("Receipt tidak ditemukan setelah dibuat.")
        _, pdf_path = receipt_and_path
        return OperationOutcome(
            f"Receipt {receipt.receipt_number} berhasil dibuat.",
            document_path=pdf_path,
        )

    raise OperationInputError("Tindakan tidak didukung.")


def execute_read(
    db: Session,
    *,
    intent: IntentName,
    entities: IntentEntities,
) -> OperationOutcome:
    if intent in {"search_customer", "get_customer"}:
        if intent == "get_customer":
            customer = _resolve_customer(db, entities)
            customers = [customer]
        else:
            query = entities.query or entities.customer_name
            customers, _ = list_customers(
                db,
                page=1,
                page_size=10,
                search=query,
            )
        if not customers:
            return OperationOutcome("Pelanggan tidak ditemukan.")
        return OperationOutcome(
            "Pelanggan:\n"
            + "\n".join(
                f"- ID {customer.id}: {customer.name}; "
                f"telepon {customer.phone or '-'}"
                for customer in customers
            )
        )

    if intent in {"list_services", "search_service"}:
        search = entities.query or entities.service_name
        services, _ = list_services(
            db,
            page=1,
            page_size=10,
            search=search if intent == "search_service" else search,
            is_active=True,
        )
        if not services:
            return OperationOutcome("Layanan aktif tidak ditemukan.")
        return OperationOutcome(
            "Layanan aktif:\n"
            + "\n".join(
                f"- ID {service.id}: {service.service_name}, "
                f"{_format_money(service.price)}/{service.unit}"
                for service in services
            )
        )

    if intent in {"search_order", "get_order"}:
        if intent == "get_order":
            order = _resolve_order(db, entities)
            orders = [order]
        else:
            search = entities.query or entities.order_code
            orders, _ = list_orders(
                db,
                page=1,
                page_size=10,
                search=search,
                status=None,
                date_from=entities.date_from,
                date_to=entities.date_to,
            )
        if not orders:
            return OperationOutcome("Pesanan tidak ditemukan.")
        return OperationOutcome(
            "Pesanan:\n"
            + "\n".join(
                f"- {order.order_code}: {order.status}; "
                f"total {_format_money(order.total_amount)}"
                for order in orders
            )
        )

    if intent in {"get_payment_history", "get_order_balance"}:
        order = _resolve_order(db, entities)
        history = get_order_payment_history(db, order.id)
        if history is None:
            raise ResourceNotFound("Pesanan tidak ditemukan.")
        _, payments, total_paid, remaining = history
        lines = [
            f"Riwayat pembayaran {order.order_code}:",
            f"Pembayaran berhasil: {_format_money(total_paid)}",
            f"Sisa tagihan: {_format_money(remaining)}",
        ]
        if intent == "get_payment_history":
            lines.extend(
                f"- {payment.payment_date:%d-%m-%Y %H:%M}: "
                f"{_format_money(payment.amount)} via {payment.payment_method} "
                f"({payment.payment_status})"
                for payment in payments
            )
        return OperationOutcome("\n".join(lines))

    if intent == "get_expenses":
        category_id = entities.category_id
        if entities.category_name:
            category_id = _resolve_category(db, entities).id
        expenses, total = list_expenses(
            db,
            page=1,
            page_size=10,
            search=entities.query,
            category_id=category_id,
            date_from=entities.date_from,
            date_to=entities.date_to,
            amount_min=entities.amount_min,
            amount_max=entities.amount_max,
        )
        lines = [
            f"Pengeluaran ditemukan: {total}; menampilkan {len(expenses)}."
        ]
        lines.extend(
            f"- {expense.expense_date:%d-%m-%Y}: {expense.description}; "
            f"{_format_money(expense.amount)} ({expense.category.category_name})"
            for expense in expenses
        )
        return OperationOutcome("\n".join(lines))

    if intent == "list_promotions":
        promotions, total = list_promotions(
            db,
            page=1,
            page_size=10,
            search=entities.query or entities.promo_code,
            is_active=entities.is_active if entities.is_active is not None else True,
            date_from=entities.date_from,
            date_to=entities.date_to,
        )
        if not promotions:
            return OperationOutcome("Promosi yang sesuai tidak ditemukan.")
        return OperationOutcome(
            f"Promosi ditemukan: {total}; menampilkan {len(promotions)}.\n"
            + "\n".join(
                f"- {promotion.promo_code}: {promotion.promo_name}; "
                f"{promotion.start_date:%d-%m-%Y} s.d. "
                f"{promotion.end_date:%d-%m-%Y}"
                for promotion in promotions
            )
        )

    if intent == "validate_promotion":
        promotion = _resolve_promotion(db, entities)
        order = _resolve_order(db, entities)
        result = validate_promotion(
            db,
            PromotionValidationRequest(
                promotion_id=promotion.id,
                order_id=order.id,
            ),
        )
        if not result.valid:
            return OperationOutcome(
                f"Promosi tidak dapat digunakan: {result.reason or 'tidak memenuhi syarat'}."
            )
        preview = result.discount_preview
        if preview is None:
            return OperationOutcome("Promosi valid, tetapi preview tidak tersedia.")
        return OperationOutcome(
            f"Promosi {promotion.promo_code} valid untuk {order.order_code}; "
            f"preview diskon {_format_money(preview.discount_amount)}. "
            "Pesanan dan redemption tidak diubah."
        )

    if intent == "get_receipt":
        if entities.receipt_id is not None:
            receipt = get_receipt(db, entities.receipt_id)
            receipts = [receipt] if receipt else []
        else:
            search = entities.receipt_number or entities.order_code or entities.query
            if not search:
                raise OperationInputError(
                    "Sebutkan nomor receipt, ID receipt, atau kode pesanan."
                )
            receipts, _ = list_receipts(
                db,
                page=1,
                page_size=10,
                search=search,
                date_from=None,
                date_to=None,
            )
        if not receipts:
            return OperationOutcome("Receipt tidak ditemukan.")
        if len(receipts) > 1:
            matches = ", ".join(receipt.receipt_number for receipt in receipts)
            return OperationOutcome(
                f"Ditemukan beberapa receipt: {matches}. Kirim nomor receipt."
            )
        receipt = receipts[0]
        receipt_and_path = get_receipt_pdf_path(db, receipt.id)
        if receipt_and_path is None:
            raise ResourceNotFound("Receipt tidak ditemukan.")
        _, pdf_path = receipt_and_path
        return OperationOutcome(
            f"Receipt {receipt.receipt_number} untuk "
            f"{receipt.order.order_code} siap diunduh.",
            document_path=pdf_path,
        )

    if intent in {
        "get_income_summary",
        "get_expense_summary",
        "get_profit_summary",
    }:
        return OperationOutcome(
            "Laporan keuangan belum didukung: service laporan backend belum tersedia."
        )

    if intent == "unknown":
        return OperationOutcome(
            "Permintaan belum dikenali. Coba jelaskan operasi laundry yang diinginkan."
        )

    raise OperationInputError("Intent tersebut belum didukung.")
