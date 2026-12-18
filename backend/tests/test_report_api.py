import unittest
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.database.session import get_db
from app.main import app
from app.utils.security import create_access_token, hash_password, verify_password
import test_telegram_bot as bot_tests


class ReportApiTests(unittest.TestCase):
    def setUp(self):
        bot_tests.TelegramBotTests.setUp(self)

        def override_get_db():
            with self.session_factory() as db:
                yield db

        app.dependency_overrides[get_db] = override_get_db
        self.client = TestClient(app)
        self.headers = {"Authorization": f"Bearer {create_access_token(1)}"}
        with self.engine.begin() as connection:
            for statement in (
                "UPDATE payments SET payment_date = '2026-12-05 23:30:00'",
                "INSERT INTO expenses (category_id, admin_id, expense_code, "
                "description, amount, expense_date) "
                "VALUES (1, 1, 'E1', 'Listrik', 2000, '2026-12-06 08:00:00')",
                "INSERT INTO orders (order_code, customer_id, admin_id, subtotal, "
                "total_amount, status, order_date) VALUES "
                "('ORD-X', 1, 1, 7000, 7000, 'Dibatalkan', '2026-12-02 09:00:00')",
            ):
                connection.execute(text(statement))

    def tearDown(self):
        app.dependency_overrides.clear()
        bot_tests.TelegramBotTests.tearDown(self)

    def get(self, query="", headers=None):
        return self.client.get(
            f"/api/v1/reports/dashboard{query}", headers=headers or self.headers
        )

    def test_dashboard_totals_exclude_cancelled_orders(self):
        response = self.get("?date_from=2026-12-01&date_to=2026-12-31")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        summary = body["summary"]
        for field, expected in (
            ("income", "5000"),
            ("expense", "2000"),
            ("profit", "3000"),
            ("order_value", "30000"),
            ("outstanding_balance", "25000"),
        ):
            self.assertEqual(Decimal(summary[field]), Decimal(expected), field)
        self.assertEqual(summary["order_count"], 1)
        self.assertEqual(
            {item["status"]: item["count"] for item in body["order_statuses"]},
            {
                "Menunggu": 1,
                "Diproses": 0,
                "Siap Diambil": 0,
                "Selesai": 0,
                "Dibatalkan": 1,
            },
        )
        self.assertEqual(body["trend_interval"], "day")
        self.assertEqual(len(body["trend"]), 31)
        self.assertEqual(Decimal(body["trend"][4]["income"]), Decimal("5000"))
        self.assertEqual(body["top_services"][0]["service_name"], "Cuci Kering")
        self.assertEqual(
            body["expense_categories"][0]["category_name"], "Operasional"
        )

    def test_long_period_is_grouped_by_month(self):
        body = self.get("?date_from=2026-01-01&date_to=2026-12-31").json()
        self.assertEqual(body["trend_interval"], "month")
        self.assertEqual(len(body["trend"]), 12)
        self.assertEqual(Decimal(body["trend"][11]["expense"]), Decimal("2000"))

    def test_dashboard_requires_admin_and_valid_range(self):
        self.assertEqual(
            self.client.get("/api/v1/reports/dashboard").status_code, 401
        )
        self.assertEqual(self.get().status_code, 200)
        self.assertEqual(
            self.get("?date_from=2026-12-31&date_to=2026-12-01").status_code, 422
        )

    def test_dashboard_page_is_served(self):
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn("Dashboard Laundry", page.text)
        self.assertEqual(self.client.get("/dashboard/app.js").status_code, 200)

    def test_login_password_verification(self):
        hashed = hash_password("password-percobaan")
        self.assertTrue(verify_password("password-percobaan", hashed))
        self.assertFalse(verify_password("salah", hashed))
        self.assertFalse(verify_password("salah", "bukan-hash"))


if __name__ == "__main__":
    unittest.main()
