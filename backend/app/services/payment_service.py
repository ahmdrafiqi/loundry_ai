from datetime import datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.models import Order, Payment
from app.schemas.payment import (
    PAYMENT_DEFAULT_STATUS,
    PAYMENT_STATUS_VALUES,
    PaymentRecordCreate,
    PaymentStatus,
)
from app.services.errors import (
    InvalidResourceData,
    ResourceConflict,
    ResourceNotFound,
)


_SUCCESS_STATUS = "BERHASIL"


def calculate_payment_balance(
    order_total: Decimal,
    payments: list[Payment],
    *,
    status_override: tuple[int, PaymentStatus] | None = None,
    additional_amount: Decimal | None = None,
    additional_status: PaymentStatus = PAYMENT_DEFAULT_STATUS,
) -> tuple[Decimal, Decimal]:
    total_paid = Decimal("0.00")
    for payment in payments:
        payment_status = (
            status_override[1]
            if status_override is not None and payment.id == status_override[0]
            else payment.payment_status
        )
        if payment_status == _SUCCESS_STATUS:
            total_paid += payment.amount

    if additional_amount is not None and additional_status == _SUCCESS_STATUS:
        total_paid += additional_amount

    return total_paid, order_total - total_paid


def _order_payments(
    db: Session,
    order_id: int,
    *,
    lock_rows: bool = False,
) -> list[Payment]:
    statement = (
        select(Payment)
        .where(Payment.order_id == order_id)
        .order_by(Payment.id)
    )
    if lock_rows:
        statement = statement.with_for_update().execution_options(
            populate_existing=True
        )
    return db.scalars(statement).all()


def list_payments(
    db: Session,
    *,
    page: int,
    page_size: int,
    order_id: int | None,
    payment_status: PaymentStatus | None,
    date_from: datetime | None,
    date_to: datetime | None,
) -> tuple[list[Payment], int]:
    if date_from is not None and date_to is not None and date_from > date_to:
        raise InvalidResourceData("date_from must be before or equal to date_to")

    filters = []
    if order_id is not None:
        filters.append(Payment.order_id == order_id)
    if payment_status is not None:
        filters.append(Payment.payment_status == payment_status)
    if date_from is not None:
        filters.append(Payment.payment_date >= date_from)
    if date_to is not None:
        filters.append(Payment.payment_date <= date_to)

    count_statement = select(func.count(Payment.id))
    statement = select(Payment).options(joinedload(Payment.order))
    if filters:
        count_statement = count_statement.where(*filters)
        statement = statement.where(*filters)

    total = db.scalar(count_statement) or 0
    payments = db.scalars(
        statement.order_by(Payment.payment_date.desc(), Payment.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return payments, total


def get_payment(db: Session, payment_id: int) -> Payment | None:
    return db.scalar(
        select(Payment)
        .where(Payment.id == payment_id)
        .options(joinedload(Payment.order))
    )


def get_order_payment_history(
    db: Session,
    order_id: int,
) -> tuple[Order, list[Payment], Decimal, Decimal] | None:
    order = db.get(Order, order_id)
    if order is None:
        return None

    payments = _order_payments(db, order_id)
    total_paid, remaining_balance = calculate_payment_balance(
        order.total_amount,
        payments,
    )
    return order, payments, total_paid, remaining_balance


def create_payment(
    db: Session,
    order_id: int,
    payload: PaymentRecordCreate,
) -> Payment:
    order = db.scalar(
        select(Order)
        .where(Order.id == order_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if order is None:
        raise ResourceNotFound("Order not found")
    if order.status in {"Selesai", "Dibatalkan"}:
        raise ResourceConflict(
            "Payments are not accepted for completed or cancelled orders"
        )

    payments = _order_payments(db, order_id, lock_rows=True)
    _, remaining_balance = calculate_payment_balance(
        order.total_amount,
        payments,
        additional_amount=payload.amount,
    )
    if remaining_balance < 0:
        raise ResourceConflict("Payment amount exceeds the remaining order balance")

    payment = Payment(
        order_id=order_id,
        amount=payload.amount,
        payment_method=payload.payment_method,
        notes=payload.notes,
    )
    db.add(payment)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ResourceConflict(
            "Payment conflicts with existing data or a database constraint"
        ) from exc

    db.refresh(payment)
    created_payment = get_payment(db, payment.id)
    if created_payment is None:
        raise RuntimeError("Created payment could not be reloaded")
    return created_payment


def update_payment_status(
    db: Session,
    payment_id: int,
    new_status: PaymentStatus,
) -> Payment | None:
    if new_status not in PAYMENT_STATUS_VALUES:
        raise InvalidResourceData("Unsupported payment status")

    payment_reference = db.get(Payment, payment_id)
    if payment_reference is None:
        return None

    order = db.scalar(
        select(Order)
        .where(Order.id == payment_reference.order_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if order is None:
        raise ResourceNotFound("Order not found")

    payments = _order_payments(db, order.id, lock_rows=True)
    payment = next(
        (item for item in payments if item.id == payment_id),
        None,
    )
    if payment is None:
        return None
    if payment.payment_status == new_status:
        return get_payment(db, payment_id)

    if order.status == "Selesai":
        raise ResourceConflict(
            "Pembayaran pesanan yang sudah selesai tidak dapat diubah."
        )
    if order.status == "Dibatalkan" and new_status == _SUCCESS_STATUS:
        raise ResourceConflict(
            "Pesanan yang dibatalkan tidak dapat menerima pembayaran."
        )

    _, projected_balance = calculate_payment_balance(
        order.total_amount,
        payments,
        status_override=(payment_id, new_status),
    )
    if projected_balance < 0:
        raise ResourceConflict(
            "Changing payment status would make successful payments "
            "exceed the order total"
        )

    payment.payment_status = new_status
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ResourceConflict(
            "Payment status conflicts with a database constraint"
        ) from exc

    db.refresh(payment)
    updated_payment = get_payment(db, payment_id)
    if updated_payment is None:
        raise RuntimeError("Updated payment could not be reloaded")
    return updated_payment
