from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal

from app.schemas.base import Schema
from app.schemas.order import OrderStatus


class OrderStatusCount(Schema):
    status: OrderStatus
    count: int


class TrendPoint(Schema):
    period: str
    income: Decimal
    expense: Decimal


class ServiceRanking(Schema):
    service_name: str
    unit: str
    quantity: Decimal
    order_value: Decimal


class ExpenseCategoryTotal(Schema):
    category_name: str
    total: Decimal


class BusinessSummary(Schema):
    """Cash-basis summary; income counts BERHASIL payments by payment date."""

    date_from: date
    date_to: date
    income: Decimal
    expense: Decimal
    profit: Decimal
    order_count: int
    order_value: Decimal
    new_customers: int
    outstanding_balance: Decimal
    unpaid_order_count: int


class DashboardResponse(Schema):
    summary: BusinessSummary
    order_statuses: list[OrderStatusCount]
    trend_interval: Literal["day", "month"]
    trend: list[TrendPoint]
    top_services: list[ServiceRanking]
    expense_categories: list[ExpenseCategoryTotal]
