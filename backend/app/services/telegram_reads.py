"""Read-only bot intents: lookups, listings, and business reports."""

from collections.abc import Callable
from datetime import date

from sqlalchemy.orm import Session

from app.models import Order
from app.schemas.promotion import PromotionValidationRequest
from app.schemas.telegram_intent import IntentEntities, IntentName
from app.services.customer_service import list_customers
from app.services.errors import ResourceNotFound
from app.services.expense_service import list_expense_categories, list_expenses
from app.services.order_service import list_orders
from app.services.promotion_service import list_promotions, validate_promotion
from app.services.receipt_service import (
    get_order_receipt,
    get_receipt,
    get_receipt_pdf_path,
    list_receipts,
)
from app.services.report_service import (
    get_business_summary,
    get_expense_totals_by_category,
)
from app.services.service_catalog_service import list_services
from app.services.telegram_format import (
    OperationOutcome,
    format_date,
    format_discount,
    format_money,
    format_quantity,
    order_balance,
    promotion_message,
)
from app.services.telegram_lookup import (
    OperationInputError,
    has_order_reference,
    resolve_category,
    resolve_customer,
    resolve_datetime_range,
    resolve_order,
    resolve_period,
    resolve_promotion,
)


_LIST_LIMIT = 20


def _list_outcome(
    title: str,
    lines: list[str],
    total: int,
    empty: str,
) -> OperationOutcome:
    if not lines:
        return OperationOutcome(empty)
    footer = (
        [f"... menampilkan {len(lines)} dari {total} data."]
        if total > len(lines)
        else []
    )
    return OperationOutcome("\n".join([f"{title}:", *lines, *footer]))


def _read_customers(
    db: Session, intent: IntentName, entities: IntentEntities
) -> OperationOutcome:
    if intent == "get_customer":
        customers, total = [resolve_customer(db, entities)], 1
    else:
        customers, total = list_customers(
            db,
            page=1,
            page_size=_LIST_LIMIT,
            search=entities.query or entities.customer_name or entities.phone,
        )
    return _list_outcome(
        "Pelanggan",
        [
            f"- ID {customer.id}: {customer.name}; "
            f"telepon {customer.phone or '-'}; alamat {customer.address or '-'}"
            for customer in customers
        ],
        total,
        "Pelanggan tidak ditemukan.",
    )


def _read_services(
    db: Session, _intent: IntentName, entities: IntentEntities
) -> OperationOutcome:
    active = entities.is_active is not False
    services, total = list_services(
        db,
        page=1,
        page_size=_LIST_LIMIT,
        search=entities.query or entities.service_name,
        is_active=active,
    )
    title = "Layanan aktif" if active else "Layanan nonaktif"
    return _list_outcome(
        title,
        [
            f"- ID {service.id}: {service.service_name}, "
            f"{format_money(service.price)}/{service.unit}, "
            f"{service.estimated_days} hari"
            for service in services
        ],
        total,
        f"{title} tidak ditemukan.",
    )


def _order_detail(db: Session, order: Order) -> OperationOutcome:
    _, total_paid, remaining = order_balance(db, order.id)
    completion = (
        format_date(order.estimated_completion)
        if order.estimated_completion
        else "-"
    )
    lines = [
        f"Pesanan {order.order_code} (ID {order.id})",
        f"Pelanggan: {order.customer.name}",
        f"Status: {order.status}",
        f"Masuk: {format_date(order.order_date)}",
        f"Perkiraan selesai: {completion}",
    ]
    lines.extend(
        f"- {detail.service.service_name}: {format_quantity(detail.quantity)} "
        f"{detail.service.unit} = {format_money(detail.subtotal)}"
        for detail in order.details
    )
    if order.discount_amount:
        lines.append(f"Diskon: {format_money(order.discount_amount)}")
    lines.extend(
        [
            f"Total: {format_money(order.total_amount)}",
            f"Dibayar: {format_money(total_paid)}",
            f"Sisa: {format_money(remaining)}",
        ]
    )
    if order.notes:
        lines.append(f"Catatan: {order.notes}")
    return OperationOutcome("\n".join(lines))


def _read_orders(
    db: Session, intent: IntentName, entities: IntentEntities
) -> OperationOutcome:
    if entities.order_id is not None or (
        intent == "get_order" and has_order_reference(entities)
    ):
        return _order_detail(db, resolve_order(db, entities))
    date_from, date_to = resolve_datetime_range(entities)
    orders, total = list_orders(
        db,
        page=1,
        page_size=_LIST_LIMIT,
        search=entities.order_code or entities.customer_name or entities.query,
        status=entities.status,
        date_from=date_from,
        date_to=date_to,
    )
    title = f"Pesanan {entities.status}" if entities.status else "Pesanan"
    return _list_outcome(
        title,
        [
            f"- ID {order.id}: {order.order_code}, {order.customer.name}; "
            f"{order.status}; {format_money(order.total_amount)}"
            for order in orders
        ],
        total,
        "Pesanan tidak ditemukan.",
    )


def _read_payments(
    db: Session, intent: IntentName, entities: IntentEntities
) -> OperationOutcome:
    order = resolve_order(db, entities)
    payments, total_paid, remaining = order_balance(db, order.id)
    lines = [
        f"Pembayaran {order.order_code} ({order.customer.name}):",
        f"Total tagihan: {format_money(order.total_amount)}",
        f"Pembayaran berhasil: {format_money(total_paid)}",
        f"Sisa tagihan: {format_money(remaining)}",
    ]
    if intent == "get_payment_history":
        lines.extend(
            f"- ID {payment.id}: {payment.payment_date:%d-%m-%Y %H:%M}, "
            f"{format_money(payment.amount)} via {payment.payment_method} "
            f"({payment.payment_status})"
            for payment in payments
        )
    return OperationOutcome("\n".join(lines))


def _read_expenses(
    db: Session, _intent: IntentName, entities: IntentEntities
) -> OperationOutcome:
    category_id = (
        resolve_category(db, entities).id
        if entities.category_id or entities.category_name
        else None
    )
    date_from, date_to = resolve_datetime_range(entities)
    expenses, total = list_expenses(
        db,
        page=1,
        page_size=_LIST_LIMIT,
        search=entities.query,
        category_id=category_id,
        date_from=date_from,
        date_to=date_to,
        amount_min=entities.amount_min,
        amount_max=entities.amount_max,
    )
    return _list_outcome(
        "Pengeluaran",
        [
            f"- ID {expense.id}: {format_date(expense.expense_date)}, "
            f"{expense.description}; {format_money(expense.amount)} "
            f"({expense.category.category_name})"
            for expense in expenses
        ],
        total,
        "Pengeluaran tidak ditemukan.",
    )


def _read_expense_categories(
    db: Session, _intent: IntentName, entities: IntentEntities
) -> OperationOutcome:
    categories, total = list_expense_categories(
        db, page=1, page_size=_LIST_LIMIT, search=entities.query
    )
    return _list_outcome(
        "Kategori pengeluaran",
        [
            f"- ID {category.id}: {category.category_name}"
            for category in categories
        ],
        total,
        "Kategori pengeluaran tidak ditemukan.",
    )


def _read_promotions(
    db: Session, _intent: IntentName, entities: IntentEntities
) -> OperationOutcome:
    date_from, date_to = resolve_datetime_range(entities)
    promotions, total = list_promotions(
        db,
        page=1,
        page_size=_LIST_LIMIT,
        search=entities.query or entities.promo_code,
        is_active=entities.is_active is not False,
        date_from=date_from,
        date_to=date_to,
    )
    return _list_outcome(
        "Promosi",
        [
            f"- {promotion.promo_code}: {promotion.promo_name}; diskon "
            f"{format_discount(promotion.discount_type, promotion.discount_value)}; "
            f"{format_date(promotion.start_date)} s.d. "
            f"{format_date(promotion.end_date)}"
            for promotion in promotions
        ],
        total,
        "Promosi yang sesuai tidak ditemukan.",
    )


def _read_promotion_validation(
    db: Session, _intent: IntentName, entities: IntentEntities
) -> OperationOutcome:
    promotion = resolve_promotion(db, entities)
    order = resolve_order(db, entities)
    result = validate_promotion(
        db,
        PromotionValidationRequest(
            promotion_id=promotion.id, order_id=order.id
        ),
    )
    if not result.valid or result.discount_preview is None:
        return OperationOutcome(
            f"Promosi tidak dapat digunakan. {promotion_message(result.reason)}"
        )
    return OperationOutcome(
        f"Promosi {promotion.promo_code} valid untuk {order.order_code}; "
        f"diskon {format_money(result.discount_preview.discount_amount)}. "
        "Pesanan belum diubah."
    )


def _read_receipt(
    db: Session, _intent: IntentName, entities: IntentEntities
) -> OperationOutcome:
    if entities.receipt_id is not None:
        receipt = get_receipt(db, entities.receipt_id)
    elif entities.receipt_number:
        matches, _ = list_receipts(
            db,
            page=1,
            page_size=2,
            search=entities.receipt_number,
            date_from=None,
            date_to=None,
        )
        receipt = matches[0] if len(matches) == 1 else None
    else:
        order = resolve_order(db, entities)
        receipt = get_order_receipt(db, order.id)
        if receipt is None:
            return OperationOutcome(
                f"Pesanan {order.order_code} belum memiliki nota. "
                f"Kirim: buat nota pesanan {order.id}"
            )
    if receipt is None:
        return OperationOutcome("Nota tidak ditemukan.")
    receipt_and_path = get_receipt_pdf_path(db, receipt.id)
    if receipt_and_path is None:
        raise ResourceNotFound("Nota tidak ditemukan.")
    return OperationOutcome(
        f"Nota {receipt.receipt_number} untuk {receipt.order.order_code}, "
        f"dicetak {receipt.generated_at:%d-%m-%Y %H:%M}.",
        document_path=receipt_and_path[1],
    )


def _read_report(
    db: Session, intent: IntentName, entities: IntentEntities
) -> OperationOutcome:
    today = date.today()
    date_from, date_to = resolve_period(entities) or (
        today.replace(day=1),
        today,
    )
    summary = get_business_summary(db, date_from=date_from, date_to=date_to)
    period = (
        format_date(date_from)
        if date_from == date_to
        else f"{format_date(date_from)} s.d. {format_date(date_to)}"
    )
    if intent == "get_expense_summary":
        return OperationOutcome(
            "\n".join(
                [
                    f"Laporan pengeluaran {period}",
                    f"Total: {format_money(summary.expense)}",
                    *(
                        f"- {item.category_name}: {format_money(item.total)}"
                        for item in get_expense_totals_by_category(
                            db, date_from=date_from, date_to=date_to
                        )
                    ),
                ]
            )
        )

    if intent == "get_income_summary":
        lines = [
            f"Laporan pemasukan {period}",
            f"Pembayaran diterima: {format_money(summary.income)}",
        ]
    else:
        lines = [
            f"Laporan laba {period}",
            f"Pemasukan: {format_money(summary.income)}",
            f"Pengeluaran: {format_money(summary.expense)}",
            f"Laba: {format_money(summary.profit)}",
        ]
    lines.extend(
        [
            f"Pesanan masuk: {summary.order_count} "
            f"({format_money(summary.order_value)})",
            f"Piutang saat ini: {format_money(summary.outstanding_balance)} "
            f"dari {summary.unpaid_order_count} pesanan",
        ]
    )
    return OperationOutcome("\n".join(lines))


_READS: dict[str, Callable[..., OperationOutcome]] = {
    "search_customer": _read_customers,
    "get_customer": _read_customers,
    "list_services": _read_services,
    "search_service": _read_services,
    "search_order": _read_orders,
    "get_order": _read_orders,
    "get_payment_history": _read_payments,
    "get_order_balance": _read_payments,
    "get_expenses": _read_expenses,
    "list_expense_categories": _read_expense_categories,
    "list_promotions": _read_promotions,
    "validate_promotion": _read_promotion_validation,
    "get_receipt": _read_receipt,
    "get_income_summary": _read_report,
    "get_expense_summary": _read_report,
    "get_profit_summary": _read_report,
}


def execute_read(
    db: Session,
    *,
    intent: IntentName,
    entities: IntentEntities,
) -> OperationOutcome:
    if intent == "unknown":
        return OperationOutcome(
            "Permintaan belum dikenali. Ketik /bantuan untuk melihat contoh."
        )
    reader = _READS.get(intent)
    if reader is None:
        raise OperationInputError("Intent tersebut belum didukung.")
    return reader(db, intent, entities)
