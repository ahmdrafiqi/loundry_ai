from datetime import datetime
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.models import Expense, ExpenseCategory
from app.schemas.expense import ExpenseCreate, ExpenseUpdate
from app.schemas.expense_category import (
    ExpenseCategoryCreate,
    ExpenseCategoryUpdate,
)
from app.services.errors import (
    InvalidResourceData,
    ResourceConflict,
    ResourceNotFound,
)


def list_expense_categories(
    db: Session,
    *,
    page: int,
    page_size: int,
    search: str | None,
) -> tuple[list[ExpenseCategory], int]:
    filters = []
    if search:
        filters.append(
            ExpenseCategory.category_name.ilike(f"%{search.strip()}%")
        )

    count_statement = select(func.count(ExpenseCategory.id))
    statement = select(ExpenseCategory)
    if filters:
        count_statement = count_statement.where(*filters)
        statement = statement.where(*filters)

    total = db.scalar(count_statement) or 0
    categories = db.scalars(
        statement.order_by(ExpenseCategory.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return categories, total


def get_expense_category(
    db: Session,
    category_id: int,
) -> ExpenseCategory | None:
    return db.get(ExpenseCategory, category_id)


def find_expense_category_by_name(
    db: Session,
    category_name: str,
) -> ExpenseCategory | None:
    return db.scalar(
        select(ExpenseCategory).where(
            func.lower(ExpenseCategory.category_name)
            == category_name.strip().lower()
        )
    )


def create_expense_category(
    db: Session,
    payload: ExpenseCategoryCreate,
) -> ExpenseCategory:
    category = ExpenseCategory(**payload.model_dump())
    db.add(category)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ResourceConflict(
            "Expense category conflicts with an existing record"
        ) from exc
    db.refresh(category)
    return category


def update_expense_category(
    db: Session,
    category_id: int,
    payload: ExpenseCategoryUpdate,
) -> ExpenseCategory | None:
    category = db.get(ExpenseCategory, category_id)
    if category is None:
        return None

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(category, field, value)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ResourceConflict(
            "Expense category conflicts with an existing record"
        ) from exc
    db.refresh(category)
    return category


def delete_expense_category(
    db: Session,
    category_id: int,
) -> bool | None:
    category = db.get(ExpenseCategory, category_id)
    if category is None:
        return None

    has_expenses = db.scalar(
        select(Expense.id)
        .where(Expense.category_id == category_id)
        .limit(1)
    )
    if has_expenses is not None:
        raise ResourceConflict(
            "Expense category cannot be deleted while expenses exist"
        )

    db.delete(category)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ResourceConflict(
            "Expense category is referenced by existing records"
        ) from exc
    return True


def list_expenses(
    db: Session,
    *,
    page: int,
    page_size: int,
    search: str | None,
    category_id: int | None,
    date_from: datetime | None,
    date_to: datetime | None,
    amount_min: Decimal | None,
    amount_max: Decimal | None,
) -> tuple[list[Expense], int]:
    if date_from is not None and date_to is not None and date_from > date_to:
        raise InvalidResourceData("date_from must be before or equal to date_to")
    if (
        amount_min is not None
        and amount_max is not None
        and amount_min > amount_max
    ):
        raise InvalidResourceData("amount_min must be less than or equal to amount_max")

    filters = []
    if search:
        filters.append(Expense.description.ilike(f"%{search.strip()}%"))
    if category_id is not None:
        filters.append(Expense.category_id == category_id)
    if date_from is not None:
        filters.append(Expense.expense_date >= date_from)
    if date_to is not None:
        filters.append(Expense.expense_date <= date_to)
    if amount_min is not None:
        filters.append(Expense.amount >= amount_min)
    if amount_max is not None:
        filters.append(Expense.amount <= amount_max)

    count_statement = select(func.count(Expense.id))
    statement = select(Expense).options(joinedload(Expense.category))
    if filters:
        count_statement = count_statement.where(*filters)
        statement = statement.where(*filters)

    total = db.scalar(count_statement) or 0
    expenses = db.scalars(
        statement.order_by(Expense.expense_date.desc(), Expense.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return expenses, total


def get_expense(db: Session, expense_id: int) -> Expense | None:
    return db.scalar(
        select(Expense)
        .where(Expense.id == expense_id)
        .options(joinedload(Expense.category))
    )


def find_expense_by_code(db: Session, expense_code: str) -> Expense | None:
    return db.scalar(
        select(Expense)
        .where(func.lower(Expense.expense_code) == expense_code.strip().lower())
        .options(joinedload(Expense.category))
    )


def create_expense(
    db: Session,
    payload: ExpenseCreate,
    *,
    admin_id: int | None,
    telegram_user_id: int | None = None,
) -> Expense:
    if (admin_id is None) == (telegram_user_id is None):
        raise InvalidResourceData(
            "Exactly one Admin or Telegram user source is required"
        )
    if db.get(ExpenseCategory, payload.category_id) is None:
        raise ResourceNotFound("Expense category not found")

    values = payload.model_dump(exclude={"expense_date"})
    if payload.expense_date is not None:
        values["expense_date"] = payload.expense_date
    expense = Expense(
        **values,
        admin_id=admin_id,
        telegram_user_id=telegram_user_id,
    )
    db.add(expense)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ResourceConflict(
            "Expense conflicts with an existing record or database constraint"
        ) from exc
    created_expense = get_expense(db, expense.id)
    if created_expense is None:
        raise RuntimeError("Created expense could not be reloaded")
    return created_expense


def update_expense(
    db: Session,
    expense_id: int,
    payload: ExpenseUpdate,
) -> Expense | None:
    expense = get_expense(db, expense_id)
    if expense is None:
        return None

    updates = payload.model_dump(exclude_unset=True)
    category = None
    if "category_id" in updates:
        category = db.get(ExpenseCategory, updates.pop("category_id"))
        if category is None:
            raise ResourceNotFound("Expense category not found")

    for field, value in updates.items():
        setattr(expense, field, value)
    if category is not None:
        expense.category = category

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ResourceConflict(
            "Expense conflicts with an existing record or database constraint"
        ) from exc
    updated_expense = get_expense(db, expense_id)
    if updated_expense is None:
        raise RuntimeError("Updated expense could not be reloaded")
    return updated_expense


def delete_expense(db: Session, expense_id: int) -> bool | None:
    expense = db.get(Expense, expense_id)
    if expense is None:
        return None

    db.delete(expense)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ResourceConflict(
            "Expense cannot be deleted while referenced by existing records"
        ) from exc
    return True
