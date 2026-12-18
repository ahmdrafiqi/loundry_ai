from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, selectinload

from app.models import (
    Customer,
    Order,
    OrderDetail,
    Payment,
    PromoRedemption,
    Service,
)
from app.schemas.order import AdminOrderCreate, OrderStatus
from app.services.errors import (
    InvalidResourceData,
    ResourceConflict,
    ResourceNotFound,
)


_CENT = Decimal("0.01")
_MAX_ORDER_AMOUNT = Decimal("9999999999.99")
FINAL_ORDER_STATUSES = frozenset({"Selesai", "Dibatalkan"})
_ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "Menunggu": frozenset({"Diproses", "Siap Diambil", "Selesai", "Dibatalkan"}),
    "Diproses": frozenset({"Menunggu", "Siap Diambil", "Selesai", "Dibatalkan"}),
    "Siap Diambil": frozenset({"Diproses", "Selesai", "Dibatalkan"}),
    "Selesai": frozenset(),
    "Dibatalkan": frozenset(),
}


def list_orders(
    db: Session,
    *,
    page: int,
    page_size: int,
    search: str | None,
    status: OrderStatus | None,
    date_from: datetime | None,
    date_to: datetime | None,
) -> tuple[list[Order], int]:
    if date_from is not None and date_to is not None and date_from > date_to:
        raise InvalidResourceData("date_from must be before or equal to date_to")

    filters = []
    search_term = f"%{search.strip()}%" if search else None
    if search_term:
        filters.append(
            or_(
                Order.order_code.ilike(search_term),
                Customer.name.ilike(search_term),
            )
        )
    if status is not None:
        filters.append(Order.status == status)
    if date_from is not None:
        filters.append(Order.order_date >= date_from)
    if date_to is not None:
        filters.append(Order.order_date <= date_to)

    count_statement = select(func.count(Order.id))
    statement = select(Order).options(joinedload(Order.customer))
    if search_term:
        count_statement = count_statement.join(Order.customer)
        statement = statement.join(Order.customer)
    if filters:
        count_statement = count_statement.where(*filters)
        statement = statement.where(*filters)

    total = db.scalar(count_statement) or 0
    orders = db.scalars(
        statement.order_by(Order.order_date.desc(), Order.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return orders, total


def get_order(db: Session, order_id: int) -> Order | None:
    statement = (
        select(Order)
        .where(Order.id == order_id)
        .options(
            joinedload(Order.customer),
            selectinload(Order.details).joinedload(OrderDetail.service),
            joinedload(Order.promo_redemption)
            .joinedload(PromoRedemption.promotion),
        )
    )
    return db.scalar(statement)


def create_order(
    db: Session,
    payload: AdminOrderCreate,
    *,
    admin_id: int | None,
    telegram_user_id: int | None = None,
) -> Order:
    if (admin_id is None) == (telegram_user_id is None):
        raise InvalidResourceData(
            "Exactly one Admin or Telegram user source is required"
        )
    if db.get(Customer, payload.customer_id) is None:
        raise ResourceNotFound("Customer not found")

    service_ids = {line.service_id for line in payload.details}
    services = db.scalars(
        select(Service).where(Service.id.in_(service_ids)).with_for_update()
    ).all()
    services_by_id = {service.id: service for service in services}

    missing_service_ids = service_ids - services_by_id.keys()
    if missing_service_ids:
        raise ResourceNotFound("One or more services were not found")

    inactive_service_ids = {
        service_id
        for service_id, service in services_by_id.items()
        if not service.is_active
    }
    if inactive_service_ids:
        raise ResourceConflict("Inactive services cannot be added to an order")

    detail_rows: list[OrderDetail] = []
    order_subtotal = Decimal("0.00")
    for line in payload.details:
        service = services_by_id[line.service_id]
        line_subtotal = (line.quantity * service.price).quantize(
            _CENT,
            rounding=ROUND_HALF_UP,
        )
        if line_subtotal > _MAX_ORDER_AMOUNT:
            raise InvalidResourceData(
                "Order amount exceeds the supported database range"
            )
        order_subtotal += line_subtotal
        detail_rows.append(
            OrderDetail(
                service=service,
                quantity=line.quantity,
                unit_price=service.price,
                subtotal=line_subtotal,
                description=line.description,
            )
        )

    if order_subtotal > _MAX_ORDER_AMOUNT:
        raise InvalidResourceData(
            "Order amount exceeds the supported database range"
        )

    order = Order(
        order_code=payload.order_code,
        customer_id=payload.customer_id,
        admin_id=admin_id,
        telegram_user_id=telegram_user_id,
        estimated_completion=payload.estimated_completion,
        subtotal=order_subtotal,
        discount_amount=Decimal("0.00"),
        total_amount=order_subtotal,
        status="Menunggu",
        notes=payload.notes,
        details=detail_rows,
    )
    db.add(order)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ResourceConflict(
            "Order conflicts with existing data or a database constraint"
        ) from exc

    db.refresh(order)
    created_order = get_order(db, order.id)
    if created_order is None:
        raise RuntimeError("Created order could not be reloaded")
    return created_order


def find_orders_by_code(db: Session, order_code: str) -> list[Order]:
    return db.scalars(
        select(Order).where(
            func.lower(Order.order_code) == order_code.strip().lower()
        )
    ).all()


def list_customer_orders(
    db: Session,
    customer_id: int,
    *,
    active_only: bool,
    limit: int,
) -> list[Order]:
    statement = select(Order).where(Order.customer_id == customer_id)
    if active_only:
        statement = statement.where(Order.status.not_in(FINAL_ORDER_STATUSES))
    return db.scalars(
        statement.order_by(Order.order_date.desc(), Order.id.desc()).limit(limit)
    ).all()


def check_status_transition(
    order: Order,
    new_status: OrderStatus,
    total_paid: Decimal,
) -> None:
    """Raise ResourceConflict when the status change breaks a business rule."""
    if order.status == new_status:
        raise ResourceConflict(f"Pesanan sudah berstatus {new_status}.")
    if new_status not in _ALLOWED_TRANSITIONS[order.status]:
        raise ResourceConflict(
            f"Status pesanan tidak dapat diubah dari {order.status} "
            f"menjadi {new_status}."
        )
    if new_status == "Selesai" and total_paid < order.total_amount:
        raise ResourceConflict(
            "Pesanan belum lunas. Catat pelunasan sebelum menyelesaikan pesanan."
        )
    if new_status == "Dibatalkan" and total_paid > 0:
        raise ResourceConflict(
            "Pesanan sudah memiliki pembayaran. Batalkan pembayarannya dulu "
            "sebelum membatalkan pesanan."
        )


def update_order_status(
    db: Session,
    order_id: int,
    new_status: OrderStatus,
) -> Order | None:
    order = db.scalar(
        select(Order)
        .where(Order.id == order_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if order is None:
        return None

    successful_payments = db.scalars(
        select(Payment.amount)
        .where(
            Payment.order_id == order_id,
            Payment.payment_status == "BERHASIL",
        )
        .with_for_update()
    ).all()
    check_status_transition(
        order,
        new_status,
        sum(successful_payments, Decimal("0.00")),
    )

    order.status = new_status
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ResourceConflict(
            "Order status conflicts with a database constraint"
        ) from exc

    db.refresh(order)
    return get_order(db, order_id)
