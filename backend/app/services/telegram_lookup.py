"""Resolve names, codes and periods from chat messages to database records."""

from datetime import date, datetime, time, timedelta

from sqlalchemy.orm import Session

from app.models import (
    Customer,
    Expense,
    ExpenseCategory,
    Order,
    Promotion,
    Service,
)
from app.schemas.telegram_intent import IntentEntities
from app.services.customer_service import (
    find_customers_by_name,
    get_customer,
    list_customers,
)
from app.services.errors import ResourceConflict, ResourceNotFound
from app.services.expense_service import (
    find_expense_by_code,
    find_expense_category_by_name,
    get_expense,
    get_expense_category,
    list_expense_categories,
)
from app.services.order_service import (
    find_orders_by_code,
    get_order,
    list_customer_orders,
)
from app.services.promotion_service import find_promotion_by_code, get_promotion
from app.services.service_catalog_service import (
    find_service_by_name,
    get_service,
    list_services,
)


_SUGGESTION_LIMIT = 5


class AmbiguousEntity(Exception):
    """Raised when a name matches multiple records and an ID is needed."""


class OperationInputError(Exception):
    """Raised when business input is invalid before an operation is prepared."""


def local_datetime(value: datetime) -> datetime:
    """Drop the offset a model may add; chat times are business-local times."""
    return value.replace(tzinfo=None)


def end_of_day(value: datetime) -> datetime:
    """Treat a bare date as the whole day so ranges include their last day."""
    value = local_datetime(value)
    if value.time() == time.min:
        return value.replace(hour=23, minute=59, second=59)
    return value


def resolve_period(
    entities: IntentEntities,
    *,
    today: date | None = None,
) -> tuple[date, date] | None:
    """Return the requested inclusive date range, or None when unspecified."""
    today = today or date.today()
    if entities.date_from is not None or entities.date_to is not None:
        end = entities.date_to.date() if entities.date_to else today
        start = (
            entities.date_from.date()
            if entities.date_from
            else end.replace(day=1)
        )
        return start, end
    if entities.period is None:
        return None

    week_start = today - timedelta(days=today.weekday())
    month_start = today.replace(day=1)
    previous_month_end = month_start - timedelta(days=1)
    yesterday = today - timedelta(days=1)
    return {
        "today": (today, today),
        "yesterday": (yesterday, yesterday),
        "this_week": (week_start, today),
        "last_week": (
            week_start - timedelta(days=7),
            week_start - timedelta(days=1),
        ),
        "this_month": (month_start, today),
        "last_month": (previous_month_end.replace(day=1), previous_month_end),
        "this_year": (today.replace(month=1, day=1), today),
    }[entities.period]


def resolve_datetime_range(
    entities: IntentEntities,
) -> tuple[datetime | None, datetime | None]:
    period = resolve_period(entities)
    if period is None:
        return None, None
    return (
        datetime.combine(period[0], time.min),
        datetime.combine(period[1], time(23, 59, 59)),
    )


def resolve_customer(db: Session, entities: IntentEntities) -> Customer:
    if entities.customer_id is not None:
        customer = get_customer(db, entities.customer_id)
        if customer is None:
            raise ResourceNotFound("Pelanggan tidak ditemukan.")
        return customer

    name = entities.customer_name or entities.query
    if not name:
        raise OperationInputError("Sebutkan nama atau ID pelanggan.")
    matches = find_customers_by_name(db, name)
    if len(matches) == 1:
        return matches[0]
    if matches:
        options = ", ".join(
            f"{customer.name} (ID {customer.id}, telp {customer.phone or '-'})"
            for customer in matches
        )
        raise AmbiguousEntity(
            f"Nama pelanggan cocok dengan beberapa data: {options}. "
            "Kirim ulang dengan ID pelanggan."
        )

    similar, _ = list_customers(
        db, page=1, page_size=_SUGGESTION_LIMIT, search=name
    )
    if similar:
        options = ", ".join(
            f"{customer.name} (ID {customer.id})" for customer in similar
        )
        raise ResourceNotFound(
            f"Pelanggan bernama persis '{name}' tidak ditemukan. "
            f"Yang mirip: {options}."
        )
    raise ResourceNotFound(
        f"Pelanggan '{name}' tidak ditemukan. Daftarkan dulu, misalnya: "
        f"tambah pelanggan {name} nomor 0812xxxx."
    )


def resolve_service(
    db: Session,
    *,
    service_id: int | None,
    service_name: str | None,
    require_active: bool = True,
) -> Service:
    if service_id is not None:
        service = get_service(db, service_id)
    elif service_name:
        service = find_service_by_name(db, service_name)
    else:
        raise OperationInputError("Sebutkan nama atau ID layanan.")

    if service is None:
        available, _ = list_services(
            db, page=1, page_size=20, search=None, is_active=True
        )
        names = ", ".join(item.service_name for item in available) or "belum ada"
        label = f" '{service_name}'" if service_name else ""
        raise ResourceNotFound(
            f"Layanan{label} tidak ditemukan. Layanan tersedia: {names}."
        )
    if require_active and not service.is_active:
        raise ResourceConflict("Layanan tersebut sedang tidak aktif.")
    return service


def has_order_reference(entities: IntentEntities) -> bool:
    return bool(
        entities.order_id
        or entities.order_code
        or entities.customer_id
        or entities.customer_name
        or entities.query
    )


def resolve_order(db: Session, entities: IntentEntities) -> Order:
    """Find one order by ID, by code, or as a customer's only open order."""
    if entities.order_id is not None:
        order = get_order(db, entities.order_id)
        if order is None:
            raise ResourceNotFound("Pesanan tidak ditemukan.")
        return order

    code = (entities.order_code or entities.query or "").strip().lstrip("#")
    if code:
        match = find_orders_by_code(db, code)
        if match:
            return get_order(db, match[0].id) or match[0]
        if code.isdecimal():
            order = get_order(db, int(code))
            if order is not None:
                return order
        if entities.order_code:
            raise ResourceNotFound(f"Pesanan {code} tidak ditemukan.")

    if not (entities.customer_id or entities.customer_name or entities.query):
        raise OperationInputError(
            "Sebutkan ID pesanan, kode pesanan, atau nama pelanggan."
        )
    customer = resolve_customer(db, entities)
    orders = list_customer_orders(
        db, customer.id, active_only=True, limit=_SUGGESTION_LIMIT
    ) or list_customer_orders(
        db, customer.id, active_only=False, limit=_SUGGESTION_LIMIT
    )
    if not orders:
        raise ResourceNotFound(f"{customer.name} belum memiliki pesanan.")
    if len(orders) > 1:
        options = "\n".join(
            f"- ID {order.id}: {order.order_code} ({order.status})"
            for order in orders
        )
        raise AmbiguousEntity(
            f"{customer.name} memiliki beberapa pesanan:\n{options}\n"
            "Kirim ulang dengan ID pesanan."
        )
    return get_order(db, orders[0].id) or orders[0]


def resolve_category(db: Session, entities: IntentEntities) -> ExpenseCategory:
    if entities.category_id is not None:
        category = get_expense_category(db, entities.category_id)
    elif entities.category_name:
        category = find_expense_category_by_name(db, entities.category_name)
    else:
        raise OperationInputError("Sebutkan kategori pengeluaran.")
    if category is None:
        available, _ = list_expense_categories(
            db, page=1, page_size=20, search=None
        )
        names = ", ".join(item.category_name for item in available) or "belum ada"
        raise ResourceNotFound(
            "Kategori pengeluaran tidak ditemukan. "
            f"Kategori tersedia: {names}."
        )
    return category


def resolve_expense(db: Session, entities: IntentEntities) -> Expense:
    if entities.expense_id is not None:
        expense = get_expense(db, entities.expense_id)
    elif entities.expense_code:
        expense = find_expense_by_code(db, entities.expense_code)
    else:
        raise OperationInputError("Sebutkan ID atau kode pengeluaran.")
    if expense is None:
        raise ResourceNotFound("Pengeluaran tidak ditemukan.")
    return expense


def resolve_promotion(db: Session, entities: IntentEntities) -> Promotion:
    if entities.promotion_id is not None:
        promotion = get_promotion(db, entities.promotion_id)
    elif entities.promo_code:
        promotion = find_promotion_by_code(db, entities.promo_code)
    else:
        raise OperationInputError("Sebutkan kode atau ID promosi.")
    if promotion is None:
        raise ResourceNotFound("Promosi tidak ditemukan.")
    return promotion
