from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_admin
from app.database.session import get_db
from app.models import Admin
from app.schemas.base import PaginatedResponse
from app.schemas.order import (
    AdminOrderCreate,
    OrderStatus,
    OrderStatusUpdate,
    OrderSummaryResponse,
    OrderWithDetailsResponse,
)
from app.services.errors import (
    InvalidResourceData,
    ResourceConflict,
    ResourceNotFound,
)
from app.services.order_service import (
    create_order,
    get_order,
    list_orders,
    update_order_status,
)


router = APIRouter(
    prefix="/api/v1/orders",
    tags=["orders"],
    dependencies=[Depends(get_current_admin)],
)


@router.get("", response_model=PaginatedResponse[OrderSummaryResponse])
def read_orders(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    search: str | None = Query(default=None, min_length=1, max_length=150),
    status_filter: OrderStatus | None = Query(default=None, alias="status"),
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    db: Session = Depends(get_db),
) -> PaginatedResponse[OrderSummaryResponse]:
    try:
        orders, total = list_orders(
            db,
            page=page,
            page_size=page_size,
            search=search,
            status=status_filter,
            date_from=date_from,
            date_to=date_to,
        )
    except InvalidResourceData as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    return PaginatedResponse[OrderSummaryResponse](
        items=[OrderSummaryResponse.model_validate(order) for order in orders],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/{order_id}", response_model=OrderWithDetailsResponse)
def read_order(
    order_id: int,
    db: Session = Depends(get_db),
) -> OrderWithDetailsResponse:
    order = get_order(db, order_id)
    if order is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Order not found",
        )
    return OrderWithDetailsResponse.model_validate(order)


@router.post(
    "",
    response_model=OrderWithDetailsResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_order(
    payload: AdminOrderCreate,
    db: Session = Depends(get_db),
    current_admin: Admin = Depends(get_current_admin),
) -> OrderWithDetailsResponse:
    try:
        order = create_order(db, payload, admin_id=current_admin.id)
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
    return OrderWithDetailsResponse.model_validate(order)


@router.patch("/{order_id}/status", response_model=OrderWithDetailsResponse)
def edit_order_status(
    order_id: int,
    payload: OrderStatusUpdate,
    db: Session = Depends(get_db),
) -> OrderWithDetailsResponse:
    try:
        order = update_order_status(db, order_id, payload.status)
    except ResourceConflict as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    if order is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Order not found",
        )
    return OrderWithDetailsResponse.model_validate(order)
