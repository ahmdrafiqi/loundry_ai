from fastapi import FastAPI

from app.api.auth import router as auth_router
from app.api.customers import router as customers_router
from app.api.expense_categories import router as expense_categories_router
from app.api.expenses import router as expenses_router
from app.api.health import router as health_router
from app.api.orders import router as orders_router
from app.api.payments import router as payments_router
from app.api.promotions import router as promotions_router
from app.api.receipts import router as receipts_router
from app.api.services import router as services_router


app = FastAPI(
    title="Laundry Management API",
    version="0.1.0",
)
app.include_router(health_router)
app.include_router(auth_router)
app.include_router(customers_router)
app.include_router(expense_categories_router)
app.include_router(expenses_router)
app.include_router(services_router)
app.include_router(orders_router)
app.include_router(payments_router)
app.include_router(promotions_router)
app.include_router(receipts_router)
