import os
import secrets
from datetime import datetime
from pathlib import Path

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, joinedload, selectinload

from app.config.settings import settings
from app.models import (
    Order,
    OrderDetail,
    PromoRedemption,
    Receipt,
)
from app.services.errors import (
    InvalidResourceData,
    ResourceConflict,
    ResourceNotFound,
)
from app.services.payment_service import calculate_payment_balance
from app.services.receipt_pdf import generate_receipt_pdf


class ReceiptStorageError(Exception):
    """Raised when receipt PDF storage or cleanup fails."""


class ReceiptPersistenceError(Exception):
    """Raised when receipt metadata cannot be saved."""


def _order_receipt_query():
    return select(Order).options(
        joinedload(Order.customer),
        selectinload(Order.details).joinedload(OrderDetail.service),
        selectinload(Order.payments),
        joinedload(Order.promo_redemption).joinedload(
            PromoRedemption.promotion
        ),
    )


def _write_receipt_file(
    pdf_bytes: bytes,
    *,
    receipt_number: str,
    storage_dir: Path,
) -> Path:
    try:
        storage_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ReceiptStorageError("Receipt storage directory is unavailable") from exc

    receipt_path = storage_dir / f"{receipt_number}.pdf"
    created = False
    complete = False
    try:
        with receipt_path.open("xb") as receipt_file:
            created = True
            receipt_file.write(pdf_bytes)
            receipt_file.flush()
            os.fsync(receipt_file.fileno())
        complete = True
    except FileExistsError as exc:
        raise ResourceConflict("Receipt filename already exists") from exc
    except OSError as exc:
        raise ReceiptStorageError("Receipt PDF could not be stored") from exc
    finally:
        if created and not complete:
            _remove_receipt_file(receipt_path)
    return receipt_path


def _remove_receipt_file(receipt_path: Path) -> None:
    try:
        receipt_path.unlink(missing_ok=True)
    except OSError as exc:
        raise ReceiptStorageError(
            "A receipt PDF could not be cleaned up after a failed operation"
        ) from exc


def create_order_receipt(db: Session, order_id: int) -> Receipt:
    locked_order_id = db.scalar(
        select(Order.id).where(Order.id == order_id).with_for_update()
    )
    if locked_order_id is None:
        raise ResourceNotFound("Order not found")

    existing_receipt_id = db.scalar(
        select(Receipt.id).where(Receipt.order_id == order_id).limit(1)
    )
    if existing_receipt_id is not None:
        raise ResourceConflict("This order already has a receipt")

    order = db.scalar(
        _order_receipt_query().where(Order.id == order_id)
    )
    if order is None:
        raise ResourceNotFound("Order not found")

    total_paid, remaining_balance = calculate_payment_balance(
        order.total_amount,
        sorted(order.payments, key=lambda payment: (payment.payment_date, payment.id)),
    )
    generated_at = datetime.now().replace(microsecond=0)
    receipt_number = (
        f"RCP-{generated_at:%Y%m%d}-{secrets.token_hex(8).upper()}"
    )
    pdf_bytes = generate_receipt_pdf(
        receipt_number=receipt_number,
        generated_at=generated_at,
        order=order,
        total_paid=total_paid,
        remaining_balance=remaining_balance,
    )
    receipt_path = _write_receipt_file(
        pdf_bytes,
        receipt_number=receipt_number,
        storage_dir=settings.receipt_storage_dir,
    )

    receipt = Receipt(
        order_id=order_id,
        receipt_number=receipt_number,
        pdf_path=receipt_path.name,
        generated_at=generated_at,
    )
    committed = False
    try:
        db.add(receipt)
        db.commit()
        committed = True
    except IntegrityError as exc:
        raise ResourceConflict(
            "Receipt conflicts with an existing receipt or database constraint"
        ) from exc
    except SQLAlchemyError as exc:
        raise ReceiptPersistenceError(
            "Receipt metadata could not be saved"
        ) from exc
    finally:
        if not committed:
            if db.in_transaction():
                db.rollback()
            _remove_receipt_file(receipt_path)

    db.refresh(receipt)
    created_receipt = get_receipt(db, receipt.id)
    if created_receipt is None:
        raise RuntimeError("Created receipt could not be reloaded")
    return created_receipt


def list_receipts(
    db: Session,
    *,
    page: int,
    page_size: int,
    search: str | None,
    date_from: datetime | None,
    date_to: datetime | None,
) -> tuple[list[Receipt], int]:
    if date_from is not None and date_to is not None and date_from > date_to:
        raise InvalidResourceData("date_from must be before or equal to date_to")

    filters = []
    if search:
        search_term = f"%{search.strip()}%"
        filters.append(
            or_(
                Receipt.receipt_number.ilike(search_term),
                Receipt.order.has(Order.order_code.ilike(search_term)),
            )
        )
    if date_from is not None:
        filters.append(Receipt.generated_at >= date_from)
    if date_to is not None:
        filters.append(Receipt.generated_at <= date_to)

    count_statement = select(func.count(Receipt.id))
    statement = select(Receipt).options(
        joinedload(Receipt.order).joinedload(Order.customer)
    )
    if filters:
        count_statement = count_statement.where(*filters)
        statement = statement.where(*filters)

    total = db.scalar(count_statement) or 0
    receipts = db.scalars(
        statement.order_by(Receipt.generated_at.desc(), Receipt.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return receipts, total


def get_receipt(db: Session, receipt_id: int) -> Receipt | None:
    return db.scalar(
        select(Receipt)
        .where(Receipt.id == receipt_id)
        .options(joinedload(Receipt.order).joinedload(Order.customer))
    )


def get_receipt_pdf_path(
    db: Session,
    receipt_id: int,
) -> tuple[Receipt, Path] | None:
    receipt = get_receipt(db, receipt_id)
    if receipt is None:
        return None

    stored_path = receipt.pdf_path
    relative_path = Path(stored_path)
    if (
        relative_path.is_absolute()
        or relative_path.name != stored_path
        or "/" in stored_path
        or "\\" in stored_path
    ):
        raise ResourceNotFound("Receipt PDF file is not available")

    storage_root = settings.receipt_storage_dir.resolve()
    file_path = (storage_root / relative_path).resolve()
    if not file_path.is_relative_to(storage_root) or not file_path.is_file():
        raise ResourceNotFound("Receipt PDF file is not available")

    try:
        with file_path.open("rb") as receipt_file:
            if receipt_file.read(5) != b"%PDF-":
                raise ResourceNotFound("Receipt PDF file is not valid")
    except OSError as exc:
        raise ResourceNotFound("Receipt PDF file is not available") from exc
    return receipt, file_path
