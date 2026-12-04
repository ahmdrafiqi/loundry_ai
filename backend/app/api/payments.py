from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_admin
from app.database.session import get_db
from app.schemas.base import PaginatedResponse
from app.schemas.payment import (
    OrderPaymentHistoryResponse,
    PaymentRecordCreate,
    PaymentResponse,
    PaymentStatus,
    PaymentStatusUpdate,
    PaymentWithOrderResponse,
)
from app.services.errors import (
    InvalidResourceData,
    ResourceConflict,
    ResourceNotFound,
)
from app.services.payment_service import (
    create_payment,
    get_order_payment_history,
    get_payment,
    list_payments,
    update_payment_status,
)


router = APIRouter(
    prefix="/api/v1",
    tags=["payments"],
    dependencies=[Depends(get_current_admin)],
)


@router.get(
    "/payments",
    response_model=PaginatedResponse[PaymentWithOrderResponse],
)
def read_payments(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    order_id: int | None = Query(default=None, ge=1),
    payment_status: PaymentStatus | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    db: Session = Depends(get_db),
) -> PaginatedResponse[PaymentWithOrderResponse]:
    try:
        payments, total = list_payments(
            db,
            page=page,
            page_size=page_size,
            order_id=order_id,
            payment_status=payment_status,
            date_from=date_from,
            date_to=date_to,
        )
    except InvalidResourceData as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    return PaginatedResponse[PaymentWithOrderResponse](
        items=[
            PaymentWithOrderResponse.model_validate(payment)
            for payment in payments
        ],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/payments/{payment_id}",
    response_model=PaymentWithOrderResponse,
)
def read_payment(
    payment_id: int,
    db: Session = Depends(get_db),
) -> PaymentWithOrderResponse:
    payment = get_payment(db, payment_id)
    if payment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment not found",
        )
    return PaymentWithOrderResponse.model_validate(payment)


@router.get(
    "/orders/{order_id}/payments",
    response_model=OrderPaymentHistoryResponse,
)
def read_order_payments(
    order_id: int,
    db: Session = Depends(get_db),
) -> OrderPaymentHistoryResponse:
    history = get_order_payment_history(db, order_id)
    if history is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Order not found",
        )
    order, payments, total_paid, remaining_balance = history
    return OrderPaymentHistoryResponse(
        order=order,
        payments=[
            PaymentResponse.model_validate(payment)
            for payment in payments
        ],
        total_paid=total_paid,
        remaining_balance=remaining_balance,
    )


@router.post(
    "/orders/{order_id}/payments",
    response_model=PaymentWithOrderResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_order_payment(
    order_id: int,
    payload: PaymentRecordCreate,
    db: Session = Depends(get_db),
) -> PaymentWithOrderResponse:
    try:
        payment = create_payment(db, order_id, payload)
    except ResourceNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ResourceConflict as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    return PaymentWithOrderResponse.model_validate(payment)


@router.patch(
    "/payments/{payment_id}/status",
    response_model=PaymentWithOrderResponse,
)
def edit_payment_status(
    payment_id: int,
    payload: PaymentStatusUpdate,
    db: Session = Depends(get_db),
) -> PaymentWithOrderResponse:
    try:
        payment = update_payment_status(
            db,
            payment_id,
            payload.payment_status,
        )
    except ResourceNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ResourceConflict as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except InvalidResourceData as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    if payment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment not found",
        )
    return PaymentWithOrderResponse.model_validate(payment)
