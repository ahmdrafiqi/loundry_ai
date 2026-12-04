from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_admin
from app.database.session import get_db
from app.schemas.base import PaginatedResponse
from app.schemas.expense_category import (
    ExpenseCategoryCreate,
    ExpenseCategoryResponse,
    ExpenseCategoryUpdate,
)
from app.services.errors import ResourceConflict
from app.services.expense_service import (
    create_expense_category,
    delete_expense_category,
    get_expense_category,
    list_expense_categories,
    update_expense_category,
)


router = APIRouter(
    prefix="/api/v1/expense-categories",
    tags=["expense-categories"],
    dependencies=[Depends(get_current_admin)],
)


@router.get("", response_model=PaginatedResponse[ExpenseCategoryResponse])
def read_expense_categories(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    search: str | None = Query(default=None, min_length=1, max_length=100),
    db: Session = Depends(get_db),
) -> PaginatedResponse[ExpenseCategoryResponse]:
    categories, total = list_expense_categories(
        db,
        page=page,
        page_size=page_size,
        search=search,
    )
    return PaginatedResponse[ExpenseCategoryResponse](
        items=[
            ExpenseCategoryResponse.model_validate(category)
            for category in categories
        ],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/{category_id}", response_model=ExpenseCategoryResponse)
def read_expense_category(
    category_id: int,
    db: Session = Depends(get_db),
) -> ExpenseCategoryResponse:
    category = get_expense_category(db, category_id)
    if category is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Expense category not found",
        )
    return ExpenseCategoryResponse.model_validate(category)


@router.post(
    "",
    response_model=ExpenseCategoryResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_expense_category(
    payload: ExpenseCategoryCreate,
    db: Session = Depends(get_db),
) -> ExpenseCategoryResponse:
    try:
        category = create_expense_category(db, payload)
    except ResourceConflict as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    return ExpenseCategoryResponse.model_validate(category)


@router.patch("/{category_id}", response_model=ExpenseCategoryResponse)
def edit_expense_category(
    category_id: int,
    payload: ExpenseCategoryUpdate,
    db: Session = Depends(get_db),
) -> ExpenseCategoryResponse:
    try:
        category = update_expense_category(db, category_id, payload)
    except ResourceConflict as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    if category is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Expense category not found",
        )
    return ExpenseCategoryResponse.model_validate(category)


@router.delete(
    "/{category_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def remove_expense_category(
    category_id: int,
    db: Session = Depends(get_db),
) -> Response:
    try:
        deleted = delete_expense_category(db, category_id)
    except ResourceConflict as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    if deleted is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Expense category not found",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
