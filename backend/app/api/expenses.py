from datetime import datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_admin
from app.database.session import get_db
from app.models import Admin
from app.schemas.base import PaginatedResponse
from app.schemas.expense import (
    ExpenseCreate,
    ExpenseUpdate,
    ExpenseWithCategoryResponse,
)
from app.services.errors import (
    InvalidResourceData,
    ResourceConflict,
    ResourceNotFound,
)
from app.services.expense_service import (
    create_expense,
    delete_expense,
    get_expense,
    list_expenses,
    update_expense,
)


router = APIRouter(
    prefix="/api/v1/expenses",
    tags=["expenses"],
    dependencies=[Depends(get_current_admin)],
)


@router.get("", response_model=PaginatedResponse[ExpenseWithCategoryResponse])
def read_expenses(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    search: str | None = Query(default=None, min_length=1, max_length=255),
    category_id: int | None = Query(default=None, ge=1),
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    amount_min: Decimal | None = Query(default=None, ge=0),
    amount_max: Decimal | None = Query(default=None, ge=0),
    db: Session = Depends(get_db),
) -> PaginatedResponse[ExpenseWithCategoryResponse]:
    try:
        expenses, total = list_expenses(
            db,
            page=page,
            page_size=page_size,
            search=search,
            category_id=category_id,
            date_from=date_from,
            date_to=date_to,
            amount_min=amount_min,
            amount_max=amount_max,
        )
    except InvalidResourceData as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    return PaginatedResponse[ExpenseWithCategoryResponse](
        items=[
            ExpenseWithCategoryResponse.model_validate(expense)
            for expense in expenses
        ],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/{expense_id}", response_model=ExpenseWithCategoryResponse)
def read_expense(
    expense_id: int,
    db: Session = Depends(get_db),
) -> ExpenseWithCategoryResponse:
    expense = get_expense(db, expense_id)
    if expense is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Expense not found",
        )
    return ExpenseWithCategoryResponse.model_validate(expense)


@router.post(
    "",
    response_model=ExpenseWithCategoryResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_expense(
    payload: ExpenseCreate,
    db: Session = Depends(get_db),
    admin: Admin = Depends(get_current_admin),
) -> ExpenseWithCategoryResponse:
    try:
        expense = create_expense(db, payload, admin_id=admin.id)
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
    return ExpenseWithCategoryResponse.model_validate(expense)


@router.patch("/{expense_id}", response_model=ExpenseWithCategoryResponse)
def edit_expense(
    expense_id: int,
    payload: ExpenseUpdate,
    db: Session = Depends(get_db),
) -> ExpenseWithCategoryResponse:
    try:
        expense = update_expense(db, expense_id, payload)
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
    if expense is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Expense not found",
        )
    return ExpenseWithCategoryResponse.model_validate(expense)


@router.delete(
    "/{expense_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def remove_expense(
    expense_id: int,
    db: Session = Depends(get_db),
) -> Response:
    try:
        deleted = delete_expense(db, expense_id)
    except ResourceConflict as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    if deleted is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Expense not found",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
