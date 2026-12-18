from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import get_args

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    Customer,
    Expense,
    ExpenseCategory,
    Order,
    OrderDetail,
    Payment,
    Service,
)
from app.schemas.order import OrderStatus
from app.schemas.report import (
    BusinessSummary,
    DashboardResponse,
    ExpenseCategoryTotal,
    OrderStatusCount,
    ServiceRanking,
    TrendPoint,
)
from app.services.errors import InvalidResourceData


_ZERO = Decimal("0.00")
_CANCELLED = "Dibatalkan"
_PAID = "BERHASIL"
_MAX_DAILY_POINTS = 62
_MAX_REPORT_DAYS = 3660
_TOP_SERVICES = 5


def _money(value: object) -> Decimal:
    return Decimal(str(value or 0)).quantize(Decimal("0.01"))


def _bounds(date_from: date, date_to: date) -> tuple[datetime, datetime]:
    """Return an inclusive start and exclusive end covering whole days."""
    if date_from > date_to:
        raise InvalidResourceData("date_from must be before or equal to date_to")
    if (date_to - date_from).days > _MAX_REPORT_DAYS:
        raise InvalidResourceData("Report period must not exceed 10 years")
    return (
        datetime.combine(date_from, time.min),
        datetime.combine(date_to + timedelta(days=1), time.min),
    )


def _within(column, start: datetime, end: datetime):
    return (column >= start) & (column < end)


def get_business_summary(
    db: Session,
    *,
    date_from: date,
    date_to: date,
) -> BusinessSummary:
    start, end = _bounds(date_from, date_to)
    income = _money(
        db.scalar(
            select(func.sum(Payment.amount)).where(
                Payment.payment_status == _PAID,
                _within(Payment.payment_date, start, end),
            )
        )
    )
    expense = _money(
        db.scalar(
            select(func.sum(Expense.amount)).where(
                _within(Expense.expense_date, start, end)
            )
        )
    )
    order_count, order_value = db.execute(
        select(func.count(Order.id), func.sum(Order.total_amount)).where(
            Order.status != _CANCELLED,
            _within(Order.order_date, start, end),
        )
    ).one()
    new_customers = db.scalar(
        select(func.count(Customer.id)).where(
            _within(Customer.created_at, start, end)
        )
    )

    # Receivables are a current position, so they ignore the report period.
    paid_per_order = (
        select(
            Payment.order_id.label("order_id"),
            func.sum(Payment.amount).label("paid"),
        )
        .where(Payment.payment_status == _PAID)
        .group_by(Payment.order_id)
        .subquery()
    )
    remaining = Order.total_amount - func.coalesce(paid_per_order.c.paid, 0)
    unpaid_count, outstanding = db.execute(
        select(func.count(Order.id), func.sum(remaining))
        .select_from(Order)
        .outerjoin(paid_per_order, paid_per_order.c.order_id == Order.id)
        .where(Order.status != _CANCELLED, remaining > 0)
    ).one()

    return BusinessSummary(
        date_from=date_from,
        date_to=date_to,
        income=income,
        expense=expense,
        profit=income - expense,
        order_count=order_count or 0,
        order_value=_money(order_value),
        new_customers=new_customers or 0,
        outstanding_balance=_money(outstanding),
        unpaid_order_count=unpaid_count or 0,
    )


def get_expense_totals_by_category(
    db: Session,
    *,
    date_from: date,
    date_to: date,
) -> list[ExpenseCategoryTotal]:
    start, end = _bounds(date_from, date_to)
    total = func.sum(Expense.amount)
    rows = db.execute(
        select(ExpenseCategory.category_name, total)
        .join(Expense, Expense.category_id == ExpenseCategory.id)
        .where(_within(Expense.expense_date, start, end))
        .group_by(ExpenseCategory.id, ExpenseCategory.category_name)
        .order_by(total.desc(), ExpenseCategory.category_name)
    ).all()
    return [
        ExpenseCategoryTotal(category_name=name, total=_money(amount))
        for name, amount in rows
    ]


def _daily_totals(
    db: Session,
    amount_column,
    date_column,
    *conditions,
) -> dict[str, Decimal]:
    day = func.date(date_column)
    rows = db.execute(
        select(day, func.sum(amount_column)).where(*conditions).group_by(day)
    ).all()
    return {str(key): _money(amount) for key, amount in rows}


def _trend(
    db: Session,
    date_from: date,
    date_to: date,
) -> tuple[str, list[TrendPoint]]:
    start, end = _bounds(date_from, date_to)
    income = _daily_totals(
        db,
        Payment.amount,
        Payment.payment_date,
        Payment.payment_status == _PAID,
        _within(Payment.payment_date, start, end),
    )
    expense = _daily_totals(
        db,
        Expense.amount,
        Expense.expense_date,
        _within(Expense.expense_date, start, end),
    )
    day_count = (date_to - date_from).days + 1
    interval = "day" if day_count <= _MAX_DAILY_POINTS else "month"

    buckets: dict[str, list[Decimal]] = {}
    for offset in range(day_count):
        day = (date_from + timedelta(days=offset)).isoformat()
        key = day if interval == "day" else day[:7]
        bucket = buckets.setdefault(key, [_ZERO, _ZERO])
        bucket[0] += income.get(day, _ZERO)
        bucket[1] += expense.get(day, _ZERO)
    return interval, [
        TrendPoint(period=key, income=values[0], expense=values[1])
        for key, values in buckets.items()
    ]


def get_dashboard(
    db: Session,
    *,
    date_from: date,
    date_to: date,
) -> DashboardResponse:
    summary = get_business_summary(db, date_from=date_from, date_to=date_to)
    start, end = _bounds(date_from, date_to)

    status_counts = dict(
        db.execute(
            select(Order.status, func.count(Order.id))
            .where(_within(Order.order_date, start, end))
            .group_by(Order.status)
        )
        .tuples()
        .all()
    )
    order_value = func.sum(OrderDetail.subtotal)
    top_services = db.execute(
        select(
            Service.service_name,
            Service.unit,
            func.sum(OrderDetail.quantity),
            order_value,
        )
        .join(OrderDetail, OrderDetail.service_id == Service.id)
        .join(Order, Order.id == OrderDetail.order_id)
        .where(
            Order.status != _CANCELLED,
            _within(Order.order_date, start, end),
        )
        .group_by(Service.id, Service.service_name, Service.unit)
        .order_by(order_value.desc(), Service.service_name)
        .limit(_TOP_SERVICES)
    ).all()
    interval, trend = _trend(db, date_from, date_to)

    return DashboardResponse(
        summary=summary,
        order_statuses=[
            OrderStatusCount(status=status, count=status_counts.get(status, 0))
            for status in get_args(OrderStatus)
        ],
        trend_interval=interval,
        trend=trend,
        top_services=[
            ServiceRanking(
                service_name=name,
                unit=unit,
                quantity=_money(quantity),
                order_value=_money(value),
            )
            for name, unit, quantity, value in top_services
        ],
        expense_categories=get_expense_totals_by_category(
            db, date_from=date_from, date_to=date_to
        ),
    )
