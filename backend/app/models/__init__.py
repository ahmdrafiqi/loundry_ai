"""SQLAlchemy mappings for existing laundry tables.

The database view ``v_order_payment_summary`` is intentionally not mapped as a
writable table model.
"""

from app.database.base import Base
from app.models.admin import Admin
from app.models.chat_log import ChatLog
from app.models.customer import Customer
from app.models.expense import Expense
from app.models.expense_category import ExpenseCategory
from app.models.order import Order
from app.models.order_detail import OrderDetail
from app.models.payment import Payment
from app.models.promo_redemption import PromoRedemption
from app.models.promotion import Promotion
from app.models.promotion_service import PromotionService
from app.models.receipt import Receipt
from app.models.service import Service
from app.models.telegram_user import TelegramUser

__all__ = [
    "Admin",
    "Base",
    "ChatLog",
    "Customer",
    "Expense",
    "ExpenseCategory",
    "Order",
    "OrderDetail",
    "Payment",
    "PromoRedemption",
    "Promotion",
    "PromotionService",
    "Receipt",
    "Service",
    "TelegramUser",
]
