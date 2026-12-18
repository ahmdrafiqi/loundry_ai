from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Customer, Order
from app.schemas.customer import CustomerCreate, CustomerUpdate
from app.services.errors import ResourceConflict


def list_customers(
    db: Session,
    *,
    page: int,
    page_size: int,
    search: str | None,
) -> tuple[list[Customer], int]:
    filters = []
    if search:
        term = f"%{search.strip()}%"
        filters.append(or_(Customer.name.ilike(term), Customer.phone.ilike(term)))

    count_statement = select(func.count(Customer.id))
    statement = select(Customer)
    if filters:
        count_statement = count_statement.where(*filters)
        statement = statement.where(*filters)

    total = db.scalar(count_statement) or 0
    customers = db.scalars(
        statement.order_by(Customer.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return customers, total


def get_customer(db: Session, customer_id: int) -> Customer | None:
    return db.get(Customer, customer_id)


def find_customers_by_name(db: Session, name: str) -> list[Customer]:
    return db.scalars(
        select(Customer)
        .where(func.lower(Customer.name) == name.strip().lower())
        .order_by(Customer.id)
    ).all()


def create_customer(db: Session, payload: CustomerCreate) -> Customer:
    customer = Customer(**payload.model_dump())
    db.add(customer)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ResourceConflict("Customer data conflicts with an existing record") from exc
    db.refresh(customer)
    return customer


def update_customer(
    db: Session,
    customer_id: int,
    payload: CustomerUpdate,
) -> Customer | None:
    customer = db.get(Customer, customer_id)
    if customer is None:
        return None

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(customer, field, value)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ResourceConflict("Customer data conflicts with an existing record") from exc
    db.refresh(customer)
    return customer


def delete_customer(db: Session, customer_id: int) -> bool | None:
    customer = db.get(Customer, customer_id)
    if customer is None:
        return None

    has_orders = db.scalar(
        select(Order.id).where(Order.customer_id == customer_id).limit(1)
    )
    if has_orders is not None:
        raise ResourceConflict("Customer cannot be deleted while orders exist")

    db.delete(customer)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ResourceConflict("Customer is referenced by existing records") from exc
    return True
