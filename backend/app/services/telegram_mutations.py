"""Bot intents that change data.

Every intent has a ``_prepare_*`` function that validates the request and
describes the change, and an ``_execute_*`` function that runs only after the
user confirms that preview. Action payloads hold plain values so the assistant
can compare them when it re-validates before execution.
"""

import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Admin
from app.schemas.customer import CustomerCreate, CustomerUpdate
from app.schemas.expense import ExpenseCreate
from app.schemas.expense_category import ExpenseCategoryCreate
from app.schemas.order import AdminOrderCreate
from app.schemas.order_detail import OrderDetailInOrderCreate
from app.schemas.payment import PaymentRecordCreate
from app.schemas.promotion import (
    PromotionCreate,
    PromotionUpdate,
    PromotionValidationRequest,
)
from app.schemas.service import ServiceCreate, ServiceUpdate
from app.schemas.telegram_intent import IntentEntities, IntentName
from app.services.customer_service import (
    create_customer,
    delete_customer,
    find_customers_by_name,
    update_customer,
)
from app.services.errors import (
    InvalidResourceData,
    ResourceConflict,
    ResourceNotFound,
)
from app.services.expense_service import (
    create_expense,
    create_expense_category,
    delete_expense,
    find_expense_category_by_name,
)
from app.services.order_service import (
    FINAL_ORDER_STATUSES,
    check_status_transition,
    create_order,
    update_order_status,
)
from app.services.payment_service import (
    create_payment,
    get_payment,
    update_payment_status,
)
from app.services.promotion_service import (
    apply_promotion,
    create_promotion,
    find_promotion_by_code,
    update_promotion,
    validate_promotion,
)
from app.services.receipt_service import (
    create_order_receipt,
    get_order_receipt,
    get_receipt_pdf_path,
)
from app.services.service_catalog_service import (
    create_service,
    find_service_by_name,
    update_service,
)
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
    AmbiguousEntity,
    OperationInputError,
    end_of_day,
    local_datetime,
    resolve_category,
    resolve_customer,
    resolve_expense,
    resolve_order,
    resolve_promotion,
    resolve_service,
)


Action = dict[str, Any]
Prepared = tuple[Action, str]


@dataclass
class PreparedMutation:
    intent: IntentName
    entities: IntentEntities
    action: Action
    preview: str


def _generate_code(prefix: str) -> str:
    return f"{prefix}-TG-{datetime.now():%Y%m%d}-{secrets.token_hex(4).upper()}"


def _require_positive_amount(value: Decimal | None) -> Decimal:
    if value is None:
        raise OperationInputError("Sebutkan nominal transaksi.")
    if not value.is_finite() or value <= 0:
        raise InvalidResourceData("Nominal harus lebih besar dari nol.")
    return value


def _active_label(is_active: bool) -> str:
    return "aktif" if is_active else "nonaktif"


# --- Customers --------------------------------------------------------------


def _prepare_create_customer(
    db: Session, entities: IntentEntities, _reserved: Action
) -> Prepared:
    name = (entities.customer_name or "").strip()
    if not name:
        raise OperationInputError("Sebutkan nama pelanggan.")
    payload = CustomerCreate(
        name=name, phone=entities.phone, address=entities.address
    )
    lines = [
        "Pelanggan yang akan dibuat:",
        f"Nama: {payload.name}",
        f"Telepon: {payload.phone or '-'}",
        f"Alamat: {payload.address or '-'}",
    ]
    same_name = find_customers_by_name(db, name)
    if same_name:
        ids = ", ".join(str(customer.id) for customer in same_name)
        lines.append(f"Perhatian: nama ini sudah terdaftar (ID {ids}).")
    return payload.model_dump(), "\n".join(lines)


def _execute_create_customer(
    db: Session, action: Action, _user_id: int
) -> OperationOutcome:
    customer = create_customer(db, CustomerCreate.model_validate(action))
    return OperationOutcome(
        f"Pelanggan berhasil dibuat: {customer.name} (ID {customer.id})."
    )


def _prepare_update_customer(
    db: Session, entities: IntentEntities, _reserved: Action
) -> Prepared:
    customer = resolve_customer(db, entities)
    changes = {
        field: value
        for field, value in (
            ("name", entities.new_name),
            ("phone", entities.phone),
            ("address", entities.address),
        )
        if value
    }
    if not changes:
        raise OperationInputError(
            "Sebutkan nama, telepon, atau alamat yang baru."
        )
    CustomerUpdate(**changes)
    labels = {"name": "Nama", "phone": "Telepon", "address": "Alamat"}
    lines = [f"Data pelanggan {customer.name} (ID {customer.id}) akan diubah:"]
    lines.extend(
        f"{labels[field]}: {getattr(customer, field) or '-'} -> {value}"
        for field, value in changes.items()
    )
    return {"customer_id": customer.id, "changes": changes}, "\n".join(lines)


def _execute_update_customer(
    db: Session, action: Action, _user_id: int
) -> OperationOutcome:
    customer = update_customer(
        db, action["customer_id"], CustomerUpdate(**action["changes"])
    )
    if customer is None:
        raise ResourceNotFound("Pelanggan tidak ditemukan.")
    return OperationOutcome(
        f"Data pelanggan {customer.name} (ID {customer.id}) berhasil diubah."
    )


def _prepare_delete_customer(
    db: Session, entities: IntentEntities, _reserved: Action
) -> Prepared:
    customer = resolve_customer(db, entities)
    return (
        {"customer_id": customer.id, "name": customer.name},
        f"Pelanggan {customer.name} (ID {customer.id}) akan dihapus permanen.",
    )


def _execute_delete_customer(
    db: Session, action: Action, _user_id: int
) -> OperationOutcome:
    try:
        deleted = delete_customer(db, action["customer_id"])
    except ResourceConflict:
        raise ResourceConflict(
            f"{action['name']} memiliki riwayat pesanan, jadi tidak dapat "
            "dihapus."
        ) from None
    if not deleted:
        raise ResourceNotFound("Pelanggan tidak ditemukan.")
    return OperationOutcome(f"Pelanggan {action['name']} berhasil dihapus.")


# --- Services ---------------------------------------------------------------


def _prepare_create_service(
    db: Session, entities: IntentEntities, _reserved: Action
) -> Prepared:
    name = (entities.service_name or "").strip()
    if not name:
        raise OperationInputError("Sebutkan nama layanan.")
    if find_service_by_name(db, name) is not None:
        raise ResourceConflict(f"Layanan {name} sudah ada.")
    payload = ServiceCreate(
        service_name=name,
        price=_require_positive_amount(entities.price),
        unit=entities.unit or "kg",
        estimated_days=(
            1 if entities.estimated_days is None else entities.estimated_days
        ),
    )
    preview = (
        "Layanan yang akan dibuat:\n"
        f"Nama: {payload.service_name}\n"
        f"Harga: {format_money(payload.price)}/{payload.unit}\n"
        f"Estimasi: {payload.estimated_days} hari"
    )
    return payload.model_dump(mode="json"), preview


def _execute_create_service(
    db: Session, action: Action, _user_id: int
) -> OperationOutcome:
    service = create_service(db, ServiceCreate.model_validate(action))
    return OperationOutcome(
        f"Layanan berhasil dibuat: {service.service_name} (ID {service.id})."
    )


def _prepare_update_service(
    db: Session, entities: IntentEntities, _reserved: Action
) -> Prepared:
    service = resolve_service(
        db,
        service_id=entities.service_id,
        service_name=entities.service_name,
        require_active=False,
    )
    if entities.price is not None:
        _require_positive_amount(entities.price)
    changes = {
        field: value
        for field, value in (
            ("service_name", entities.new_name),
            ("price", entities.price),
            ("unit", entities.unit),
            ("estimated_days", entities.estimated_days),
            ("is_active", entities.is_active),
        )
        if value is not None
    }
    if not changes:
        raise OperationInputError(
            "Sebutkan harga, satuan, estimasi, nama baru, atau status aktif."
        )
    payload = ServiceUpdate(**changes)
    fields: dict[str, tuple[str, Callable[[Any], str]]] = {
        "service_name": ("Nama", str),
        "price": ("Harga", format_money),
        "unit": ("Satuan", str),
        "estimated_days": ("Estimasi (hari)", str),
        "is_active": ("Status", _active_label),
    }
    lines = [f"Layanan {service.service_name} (ID {service.id}) akan diubah:"]
    for field, value in changes.items():
        label, show = fields[field]
        lines.append(f"{label}: {show(getattr(service, field))} -> {show(value)}")
    action = {
        "service_id": service.id,
        "changes": payload.model_dump(mode="json", exclude_unset=True),
    }
    return action, "\n".join(lines)


def _execute_update_service(
    db: Session, action: Action, _user_id: int
) -> OperationOutcome:
    service = update_service(
        db, action["service_id"], ServiceUpdate(**action["changes"])
    )
    if service is None:
        raise ResourceNotFound("Layanan tidak ditemukan.")
    return OperationOutcome(
        f"Layanan {service.service_name} berhasil diubah: "
        f"{format_money(service.price)}/{service.unit}, "
        f"{_active_label(service.is_active)}."
    )


# --- Orders -----------------------------------------------------------------


def _order_completion(
    entities: IntentEntities, reserved: Action, days: int
) -> datetime:
    if entities.estimated_completion:
        return local_datetime(entities.estimated_completion)
    if reserved.get("estimated_completion"):
        # Keep the previewed date stable between preview and confirmation.
        return datetime.fromisoformat(reserved["estimated_completion"])
    return datetime.now().replace(second=0, microsecond=0) + timedelta(days=days)


def _prepare_create_order(
    db: Session, entities: IntentEntities, reserved: Action
) -> Prepared:
    customer = resolve_customer(db, entities)
    if not entities.items:
        raise OperationInputError("Tambahkan minimal satu layanan.")
    order_code = reserved.get("order_code") or _generate_code("ORD")
    items = []
    item_lines = []
    total = Decimal("0.00")
    longest_days = 0
    for item in entities.items:
        if item.quantity is None:
            raise OperationInputError("Sebutkan kuantitas setiap layanan.")
        if not item.quantity.is_finite() or item.quantity <= 0:
            raise InvalidResourceData(
                "Kuantitas layanan harus lebih besar dari nol."
            )
        service = resolve_service(
            db, service_id=item.service_id, service_name=item.service_name
        )
        line = OrderDetailInOrderCreate(
            service_id=service.id,
            quantity=item.quantity,
            description=item.description,
        )
        line_total = (line.quantity * service.price).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        total += line_total
        longest_days = max(longest_days, service.estimated_days)
        items.append(line.model_dump(mode="json"))
        item_lines.append(
            f"- {service.service_name}: {format_quantity(line.quantity)} "
            f"{service.unit} x {format_money(service.price)} = "
            f"{format_money(line_total)}"
        )

    completion = _order_completion(entities, reserved, longest_days)
    lines = [
        "Pesanan yang akan dibuat:",
        f"Kode pesanan: {order_code}",
        f"Pelanggan: {customer.name} (ID {customer.id})",
        *item_lines,
        f"Total: {format_money(total)}",
        f"Perkiraan selesai: {format_date(completion)}",
    ]
    if entities.notes:
        lines.append(f"Catatan: {entities.notes}")
    if entities.promo_code:
        lines.append(
            f"Promo {entities.promo_code} belum dihitung. Setelah pesanan "
            f"dibuat, kirim: pakai promo {entities.promo_code} untuk pesanan "
            f"{order_code}"
        )
    action = {
        "order_code": order_code,
        "customer_id": customer.id,
        "estimated_completion": completion.isoformat(),
        "notes": entities.notes,
        "details": items,
    }
    return action, "\n".join(lines)


def _execute_create_order(
    db: Session, action: Action, user_id: int
) -> OperationOutcome:
    order = create_order(
        db,
        AdminOrderCreate.model_validate(action),
        admin_id=None,
        telegram_user_id=user_id,
    )
    return OperationOutcome(
        f"Pesanan berhasil dibuat. ID: {order.id}; kode: {order.order_code}; "
        f"total: {format_money(order.total_amount)}."
    )


def _prepare_update_order_status(
    db: Session, entities: IntentEntities, _reserved: Action
) -> Prepared:
    order = resolve_order(db, entities)
    if entities.status is None:
        raise OperationInputError("Sebutkan status pesanan yang baru.")
    _, total_paid, _ = order_balance(db, order.id)
    check_status_transition(order, entities.status, total_paid)
    action = {"order_id": order.id, "new_status": entities.status}
    preview = (
        f"Status pesanan {order.order_code} ({order.customer.name}) akan "
        f"diubah dari {order.status} menjadi {entities.status}."
    )
    return action, preview


def _execute_update_order_status(
    db: Session, action: Action, _user_id: int
) -> OperationOutcome:
    order = update_order_status(db, action["order_id"], action["new_status"])
    if order is None:
        raise ResourceNotFound("Pesanan tidak ditemukan.")
    return OperationOutcome(
        f"Status pesanan {order.order_code} berhasil diubah "
        f"menjadi {order.status}."
    )


# --- Payments ---------------------------------------------------------------


def _prepare_create_payment(
    db: Session, entities: IntentEntities, _reserved: Action
) -> Prepared:
    order = resolve_order(db, entities)
    if order.status in FINAL_ORDER_STATUSES:
        raise ResourceConflict(
            "Pembayaran tidak diterima untuk pesanan selesai atau dibatalkan."
        )
    amount = _require_positive_amount(entities.amount)
    _, _, remaining = order_balance(db, order.id)
    if amount > remaining:
        raise ResourceConflict(
            f"Nominal melebihi sisa tagihan {format_money(remaining)}."
        )
    payload = PaymentRecordCreate(
        amount=amount,
        payment_method=(entities.payment_method or "CASH").strip().upper(),
        notes=entities.notes,
    )
    action = {
        "order_id": order.id,
        "order_code": order.order_code,
        "payment": payload.model_dump(mode="json"),
    }
    preview = (
        "Pembayaran yang akan dicatat:\n"
        f"Pesanan: {order.order_code} ({order.customer.name})\n"
        f"Nominal: {format_money(amount)}\n"
        f"Metode: {payload.payment_method}\n"
        f"Sisa tagihan: {format_money(remaining)} -> "
        f"{format_money(remaining - amount)}"
    )
    return action, preview


def _execute_create_payment(
    db: Session, action: Action, _user_id: int
) -> OperationOutcome:
    payment = create_payment(
        db,
        action["order_id"],
        PaymentRecordCreate.model_validate(action["payment"]),
    )
    _, _, remaining = order_balance(db, action["order_id"])
    state = (
        "Pesanan lunas."
        if remaining == 0
        else f"Sisa tagihan: {format_money(remaining)}."
    )
    return OperationOutcome(
        f"Pembayaran berhasil dicatat untuk {action['order_code']}: "
        f"{format_money(payment.amount)} (ID pembayaran {payment.id}). {state}"
    )


def _prepare_cancel_payment(
    db: Session, entities: IntentEntities, _reserved: Action
) -> Prepared:
    if entities.payment_id is not None:
        payment = get_payment(db, entities.payment_id)
        if payment is None:
            raise ResourceNotFound("Pembayaran tidak ditemukan.")
    else:
        order = resolve_order(db, entities)
        payments, _, _ = order_balance(db, order.id)
        successful = [
            item for item in payments if item.payment_status == "BERHASIL"
        ]
        if not successful:
            raise ResourceNotFound(
                f"Pesanan {order.order_code} tidak memiliki pembayaran berhasil."
            )
        if len(successful) > 1:
            options = "\n".join(
                f"- ID {item.id}: {format_money(item.amount)} "
                f"({format_date(item.payment_date)})"
                for item in successful
            )
            raise AmbiguousEntity(
                f"Ada beberapa pembayaran:\n{options}\n"
                "Kirim ulang dengan ID pembayaran."
            )
        payment = successful[0]
    if payment.payment_status != "BERHASIL":
        raise ResourceConflict(
            f"Pembayaran ID {payment.id} berstatus {payment.payment_status}."
        )
    if payment.order.status == "Selesai":
        raise ResourceConflict(
            "Pembayaran pesanan yang sudah selesai tidak dapat diubah."
        )
    preview = (
        f"Pembayaran ID {payment.id} sebesar {format_money(payment.amount)} "
        f"untuk {payment.order.order_code} akan dibatalkan."
    )
    return {"payment_id": payment.id}, preview


def _execute_cancel_payment(
    db: Session, action: Action, _user_id: int
) -> OperationOutcome:
    payment = update_payment_status(db, action["payment_id"], "DIBATALKAN")
    if payment is None:
        raise ResourceNotFound("Pembayaran tidak ditemukan.")
    return OperationOutcome(f"Pembayaran ID {payment.id} berhasil dibatalkan.")


# --- Expenses ---------------------------------------------------------------


def _prepare_create_expense(
    db: Session, entities: IntentEntities, reserved: Action
) -> Prepared:
    category = resolve_category(db, entities)
    amount = _require_positive_amount(entities.amount)
    description = (entities.description or "").strip()
    if not description:
        raise OperationInputError("Sebutkan deskripsi pengeluaran.")
    if entities.expense_date is not None:
        expense_date = local_datetime(entities.expense_date)
    elif entities.period == "yesterday":
        expense_date = datetime.combine(
            date.today() - timedelta(days=1), time.min
        )
    else:
        expense_date = None
    payload = ExpenseCreate(
        category_id=category.id,
        expense_code=reserved.get("expense_code") or _generate_code("EXP"),
        description=description,
        amount=amount,
        expense_date=expense_date,
        notes=entities.notes,
    )
    preview = (
        "Pengeluaran yang akan dicatat:\n"
        f"Kategori: {category.category_name}\n"
        f"Deskripsi: {payload.description}\n"
        f"Nominal: {format_money(amount)}\n"
        f"Tanggal: {format_date(expense_date) if expense_date else 'hari ini'}\n"
        f"Kode: {payload.expense_code}"
    )
    return payload.model_dump(mode="json"), preview


def _execute_create_expense(
    db: Session, action: Action, user_id: int
) -> OperationOutcome:
    expense = create_expense(
        db,
        ExpenseCreate.model_validate(action),
        admin_id=None,
        telegram_user_id=user_id,
    )
    return OperationOutcome(
        f"Pengeluaran berhasil dicatat: {expense.expense_code} "
        f"(ID {expense.id}); {format_money(expense.amount)}."
    )


def _prepare_delete_expense(
    db: Session, entities: IntentEntities, _reserved: Action
) -> Prepared:
    expense = resolve_expense(db, entities)
    preview = (
        f"Pengeluaran ID {expense.id} akan dihapus permanen:\n"
        f"{expense.description}, {format_money(expense.amount)} "
        f"({format_date(expense.expense_date)})"
    )
    return {"expense_id": expense.id, "code": expense.expense_code}, preview


def _execute_delete_expense(
    db: Session, action: Action, _user_id: int
) -> OperationOutcome:
    if not delete_expense(db, action["expense_id"]):
        raise ResourceNotFound("Pengeluaran tidak ditemukan.")
    return OperationOutcome(f"Pengeluaran {action['code']} berhasil dihapus.")


def _prepare_create_expense_category(
    db: Session, entities: IntentEntities, _reserved: Action
) -> Prepared:
    if not entities.category_name:
        raise OperationInputError("Sebutkan nama kategori pengeluaran.")
    if find_expense_category_by_name(db, entities.category_name) is not None:
        raise ResourceConflict("Kategori pengeluaran tersebut sudah ada.")
    payload = ExpenseCategoryCreate(
        category_name=entities.category_name,
        description=entities.description,
    )
    return (
        payload.model_dump(),
        f"Kategori pengeluaran yang akan dibuat: {payload.category_name}",
    )


def _execute_create_expense_category(
    db: Session, action: Action, _user_id: int
) -> OperationOutcome:
    category = create_expense_category(
        db, ExpenseCategoryCreate.model_validate(action)
    )
    return OperationOutcome(f"Kategori {category.category_name} berhasil dibuat.")


# --- Promotions -------------------------------------------------------------


def _promotion_owner_id(db: Session) -> int:
    # The schema requires an Admin owner, and Telegram accounts have none, so
    # promotions made in chat belong to the first active Admin.
    admin_id = db.scalar(
        select(Admin.id)
        .where(Admin.is_active.is_(True))
        .order_by(Admin.id)
        .limit(1)
    )
    if admin_id is None:
        raise ResourceConflict(
            "Promosi memerlukan akun Admin. Buat Admin pertama terlebih dahulu."
        )
    return admin_id


def _prepare_create_promotion(
    db: Session, entities: IntentEntities, _reserved: Action
) -> Prepared:
    if not entities.promo_code:
        raise OperationInputError("Sebutkan kode promosi.")
    if entities.end_date is None:
        raise OperationInputError("Sebutkan tanggal berakhir promosi.")
    if find_promotion_by_code(db, entities.promo_code) is not None:
        raise ResourceConflict("Kode promosi tersebut sudah dipakai.")
    admin_id = _promotion_owner_id(db)
    value = _require_positive_amount(entities.discount_value)
    discount_type = entities.discount_type or (
        "PERCENTAGE" if value <= 100 else "FIXED"
    )
    if discount_type == "PERCENTAGE" and value > 100:
        raise InvalidResourceData("Diskon persen maksimal 100.")
    start_date = (
        local_datetime(entities.start_date)
        if entities.start_date
        else datetime.combine(date.today(), time.min)
    )
    end_date = end_of_day(entities.end_date)
    if end_date <= start_date:
        raise InvalidResourceData(
            "Tanggal berakhir promosi harus setelah tanggal mulai."
        )
    service = (
        resolve_service(
            db,
            service_id=entities.service_id,
            service_name=entities.service_name,
        )
        if entities.service_id or entities.service_name
        else None
    )
    payload = PromotionCreate(
        promo_name=entities.promo_name or entities.promo_code,
        promo_code=entities.promo_code.upper(),
        description=entities.description,
        discount_type=discount_type,
        discount_value=value,
        minimum_transaction=entities.minimum_transaction or Decimal("0"),
        maximum_discount=entities.maximum_discount or None,
        start_date=start_date,
        end_date=end_date,
        usage_limit=entities.usage_limit,
        service_ids=[service.id] if service else [],
    )
    maximum = (
        format_money(payload.maximum_discount)
        if payload.maximum_discount
        else "tidak dibatasi"
    )
    preview = (
        "Promosi yang akan dibuat:\n"
        f"Kode: {payload.promo_code}\n"
        f"Nama: {payload.promo_name}\n"
        f"Diskon: {format_discount(discount_type, value)}\n"
        f"Minimum transaksi: {format_money(payload.minimum_transaction)}\n"
        f"Diskon maksimum: {maximum}\n"
        f"Periode: {format_date(start_date)} s.d. {format_date(end_date)}\n"
        f"Kuota: {payload.usage_limit or 'tidak dibatasi'}\n"
        f"Layanan: {service.service_name if service else 'semua'}"
    )
    return (
        {"admin_id": admin_id, "promotion": payload.model_dump(mode="json")},
        preview,
    )


def _execute_create_promotion(
    db: Session, action: Action, _user_id: int
) -> OperationOutcome:
    promotion = create_promotion(
        db,
        PromotionCreate.model_validate(action["promotion"]),
        admin_id=action["admin_id"],
    )
    return OperationOutcome(f"Promosi {promotion.promo_code} berhasil dibuat.")


def _prepare_update_promotion(
    db: Session, entities: IntentEntities, _reserved: Action
) -> Prepared:
    promotion = resolve_promotion(db, entities)
    changes: Action = {}
    lines = [f"Promosi {promotion.promo_code} akan diubah:"]
    if entities.is_active is not None:
        changes["is_active"] = entities.is_active
        lines.append(
            f"Status: {_active_label(promotion.is_active)} -> "
            f"{_active_label(entities.is_active)}"
        )
    if entities.end_date is not None:
        end_date = end_of_day(entities.end_date)
        if end_date <= promotion.start_date:
            raise InvalidResourceData(
                "Tanggal berakhir promosi harus setelah tanggal mulai."
            )
        changes["end_date"] = end_date
        lines.append(
            f"Berakhir: {format_date(promotion.end_date)} -> "
            f"{format_date(end_date)}"
        )
    if entities.usage_limit is not None:
        changes["usage_limit"] = entities.usage_limit
        lines.append(
            f"Kuota: {promotion.usage_limit or 'tidak dibatasi'} -> "
            f"{entities.usage_limit}"
        )
    if not changes:
        raise OperationInputError(
            "Sebutkan status aktif, tanggal berakhir, atau kuota yang baru."
        )
    payload = PromotionUpdate(**changes)
    action = {
        "promotion_id": promotion.id,
        "changes": payload.model_dump(mode="json", exclude_unset=True),
    }
    return action, "\n".join(lines)


def _execute_update_promotion(
    db: Session, action: Action, _user_id: int
) -> OperationOutcome:
    promotion = update_promotion(
        db,
        action["promotion_id"],
        PromotionUpdate.model_validate(action["changes"]),
    )
    if promotion is None:
        raise ResourceNotFound("Promosi tidak ditemukan.")
    return OperationOutcome(f"Promosi {promotion.promo_code} berhasil diubah.")


def _prepare_apply_promotion(
    db: Session, entities: IntentEntities, _reserved: Action
) -> Prepared:
    promotion = resolve_promotion(db, entities)
    order = resolve_order(db, entities)
    if order.status in FINAL_ORDER_STATUSES:
        raise ResourceConflict(
            "Promosi tidak dapat dipakai untuk pesanan selesai atau dibatalkan."
        )
    result = validate_promotion(
        db,
        PromotionValidationRequest(
            promotion_id=promotion.id, order_id=order.id
        ),
    )
    if not result.valid or result.discount_preview is None:
        raise ResourceConflict(promotion_message(result.reason))
    discount = result.discount_preview.discount_amount
    preview = (
        f"Promosi {promotion.promo_code} akan dipakai untuk "
        f"{order.order_code} ({order.customer.name}):\n"
        f"Subtotal: {format_money(order.subtotal)}\n"
        f"Diskon: {format_money(discount)}\n"
        f"Total baru: {format_money(order.subtotal - discount)}"
    )
    return {"promotion_id": promotion.id, "order_id": order.id}, preview


def _execute_apply_promotion(
    db: Session, action: Action, _user_id: int
) -> OperationOutcome:
    try:
        order = apply_promotion(db, PromotionValidationRequest(**action))
    except ResourceConflict as exc:
        raise ResourceConflict(promotion_message(str(exc))) from exc
    return OperationOutcome(
        f"Promosi berhasil dipakai untuk {order.order_code}. "
        f"Diskon {format_money(order.discount_amount)}; "
        f"total baru {format_money(order.total_amount)}."
    )


# --- Receipts ---------------------------------------------------------------


def _prepare_generate_receipt(
    db: Session, entities: IntentEntities, _reserved: Action
) -> Prepared:
    order = resolve_order(db, entities)
    _, total_paid, remaining = order_balance(db, order.id)
    existing = get_order_receipt(db, order.id)
    heading = (
        f"Nota {existing.receipt_number} akan diperbarui dengan data terbaru"
        if existing is not None
        else "Nota PDF akan dibuat"
    )
    preview = (
        f"{heading} untuk pesanan {order.order_code} ({order.customer.name}).\n"
        f"Total tagihan: {format_money(order.total_amount)}\n"
        f"Sudah dibayar: {format_money(total_paid)}\n"
        f"Sisa: {format_money(remaining)}"
    )
    return (
        {"order_id": order.id, "replace_existing": existing is not None},
        preview,
    )


def _execute_generate_receipt(
    db: Session, action: Action, _user_id: int
) -> OperationOutcome:
    receipt = create_order_receipt(
        db,
        action["order_id"],
        replace_existing=action["replace_existing"],
    )
    receipt_and_path = get_receipt_pdf_path(db, receipt.id)
    if receipt_and_path is None:
        raise ResourceNotFound("Nota tidak ditemukan setelah dibuat.")
    verb = "diperbarui" if action["replace_existing"] else "dibuat"
    return OperationOutcome(
        f"Nota {receipt.receipt_number} berhasil {verb}.",
        document_path=receipt_and_path[1],
    )


_MUTATIONS: dict[
    str, tuple[Callable[..., Prepared], Callable[..., OperationOutcome]]
] = {
    "create_customer": (_prepare_create_customer, _execute_create_customer),
    "update_customer": (_prepare_update_customer, _execute_update_customer),
    "delete_customer": (_prepare_delete_customer, _execute_delete_customer),
    "create_service": (_prepare_create_service, _execute_create_service),
    "update_service": (_prepare_update_service, _execute_update_service),
    "create_order": (_prepare_create_order, _execute_create_order),
    "update_order_status": (
        _prepare_update_order_status,
        _execute_update_order_status,
    ),
    "create_payment": (_prepare_create_payment, _execute_create_payment),
    "cancel_payment": (_prepare_cancel_payment, _execute_cancel_payment),
    "create_expense": (_prepare_create_expense, _execute_create_expense),
    "delete_expense": (_prepare_delete_expense, _execute_delete_expense),
    "create_expense_category": (
        _prepare_create_expense_category,
        _execute_create_expense_category,
    ),
    "create_promotion": (_prepare_create_promotion, _execute_create_promotion),
    "update_promotion": (_prepare_update_promotion, _execute_update_promotion),
    "apply_promotion": (_prepare_apply_promotion, _execute_apply_promotion),
    "generate_receipt": (_prepare_generate_receipt, _execute_generate_receipt),
}
MUTATING_INTENTS = frozenset(_MUTATIONS)


def prepare_mutation(
    db: Session,
    *,
    intent: IntentName,
    entities: IntentEntities,
    reserved_action: Action | None = None,
) -> PreparedMutation:
    handlers = _MUTATIONS.get(intent)
    if handlers is None:
        raise OperationInputError(
            "Intent ini bukan tindakan yang memerlukan konfirmasi."
        )
    action, preview = handlers[0](db, entities, reserved_action or {})
    return PreparedMutation(intent, entities, action, preview)


def execute_mutation(
    db: Session,
    *,
    telegram_user_id: int,
    prepared: PreparedMutation,
) -> OperationOutcome:
    handlers = _MUTATIONS.get(prepared.intent)
    if handlers is None:
        raise OperationInputError("Tindakan tidak didukung.")
    # End the read snapshot used for the preview so that the business checks
    # inside the services run against the latest committed data.
    db.rollback()
    return handlers[1](db, prepared.action, telegram_user_id)
