import unittest
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database.session import get_db
from app.main import app
from app.models import Admin, Customer, Order, Payment
from app.utils.security import create_access_token


TABLE_DDL = (
    """
    CREATE TABLE admins (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name VARCHAR(100) NOT NULL,
        email VARCHAR(150) NOT NULL UNIQUE,
        password VARCHAR(255) NOT NULL,
        is_active BOOLEAN NOT NULL DEFAULT 1,
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    CREATE TABLE customers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name VARCHAR(150) NOT NULL,
        phone VARCHAR(20),
        address TEXT,
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    CREATE TABLE orders (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_code VARCHAR(30) NOT NULL UNIQUE,
        customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE RESTRICT,
        admin_id INTEGER REFERENCES admins(id) ON DELETE RESTRICT,
        telegram_user_id INTEGER,
        order_date DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        estimated_completion DATETIME,
        subtotal NUMERIC(12, 2) NOT NULL DEFAULT 0,
        discount_amount NUMERIC(12, 2) NOT NULL DEFAULT 0,
        total_amount NUMERIC(12, 2) NOT NULL DEFAULT 0,
        status VARCHAR(30) NOT NULL DEFAULT 'Menunggu'
            CHECK (
                status IN (
                    'Menunggu', 'Diproses', 'Siap Diambil', 'Selesai', 'Dibatalkan'
                )
            ),
        notes TEXT,
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        CHECK (
            (admin_id IS NOT NULL AND telegram_user_id IS NULL) OR
            (admin_id IS NULL AND telegram_user_id IS NOT NULL)
        )
    )
    """,
    """
    CREATE TABLE payments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE RESTRICT,
        amount NUMERIC(12, 2) NOT NULL CHECK (amount > 0),
        payment_method VARCHAR(30) NOT NULL DEFAULT 'CASH',
        payment_status VARCHAR(20) NOT NULL DEFAULT 'BERHASIL'
            CHECK (
                payment_status IN (
                    'BERHASIL', 'MENUNGGU', 'GAGAL', 'DIBATALKAN'
                )
            ),
        payment_date DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        notes TEXT,
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """,
)


class PaymentApiTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite+pysqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )

        @event.listens_for(self.engine, "connect")
        def enable_foreign_keys(connection, _record):
            connection.execute("PRAGMA foreign_keys=ON")

        with self.engine.begin() as connection:
            for statement in TABLE_DDL:
                connection.exec_driver_sql(statement)
            connection.exec_driver_sql(
                """
                CREATE TRIGGER reject_test_payment
                BEFORE INSERT ON payments
                WHEN NEW.amount = 13.37
                BEGIN
                    SELECT RAISE(ABORT, 'injected payment failure');
                END
                """
            )

        self.session_factory = sessionmaker(
            bind=self.engine,
            autoflush=False,
            expire_on_commit=False,
        )
        with self.session_factory() as db:
            admin = Admin(
                name="Payment Test Admin",
                email="payment-test@example.invalid",
                password="test-only-hash",
                is_active=True,
            )
            customer = Customer(name="Dewi Pembayaran")
            db.add_all([admin, customer])
            db.flush()
            order = Order(
                order_code="ORD-PAY-TEST",
                customer_id=customer.id,
                admin_id=admin.id,
                telegram_user_id=None,
                subtotal=Decimal("100.00"),
                discount_amount=Decimal("0.00"),
                total_amount=Decimal("100.00"),
                status="Menunggu",
            )
            db.add(order)
            db.commit()
            self.admin_id = admin.id
            self.order_id = order.id

        def override_get_db():
            with self.session_factory() as db:
                yield db

        app.dependency_overrides[get_db] = override_get_db
        self.client = TestClient(app)
        self.headers = {
            "Authorization": f"Bearer {create_access_token(self.admin_id)}",
        }

    def tearDown(self):
        self.client.close()
        app.dependency_overrides.clear()
        self.engine.dispose()

    def record_payment(self, amount, *, order_id=None, payment_method=None):
        body = {"amount": str(amount)}
        if payment_method is not None:
            body["payment_method"] = payment_method
        return self.client.post(
            f"/api/v1/orders/{order_id or self.order_id}/payments",
            headers=self.headers,
            json=body,
        )

    def test_partial_and_final_payments_return_correct_payment_history(self):
        self.assertEqual(self.client.get("/api/v1/payments").status_code, 401)

        initial_history = self.client.get(
            f"/api/v1/orders/{self.order_id}/payments",
            headers=self.headers,
        )
        self.assertEqual(Decimal(initial_history.json()["total_paid"]), Decimal("0.00"))
        self.assertEqual(
            Decimal(initial_history.json()["remaining_balance"]),
            Decimal("100.00"),
        )

        first = self.record_payment("25.00", payment_method="CASH")
        over_remaining = self.record_payment("75.01")
        self.assertEqual(over_remaining.status_code, 409)
        second = self.record_payment("25.00", payment_method="TRANSFER")
        final = self.record_payment("50.00", payment_method="QRIS")
        self.assertEqual(
            [first.status_code, second.status_code, final.status_code], [201] * 3
        )
        self.assertEqual(first.json()["payment_status"], "BERHASIL")
        self.assertEqual(first.json()["payment_method"], "CASH")
        self.assertIsNotNone(first.json()["payment_date"])
        self.assertEqual(first.json()["order"]["id"], self.order_id)

        history = self.client.get(
            f"/api/v1/orders/{self.order_id}/payments",
            headers=self.headers,
        )
        self.assertEqual(history.status_code, 200)
        self.assertEqual(len(history.json()["payments"]), 3)
        self.assertEqual(Decimal(history.json()["total_paid"]), Decimal("100.00"))
        self.assertEqual(Decimal(history.json()["remaining_balance"]), Decimal("0.00"))

        with self.engine.connect() as connection:
            order_total = connection.scalar(
                text("SELECT total_amount FROM orders WHERE id = :order_id"),
                {"order_id": self.order_id},
            )
            payment_count = connection.scalar(
                text("SELECT COUNT(*) FROM payments WHERE order_id = :order_id"),
                {"order_id": self.order_id},
            )
        self.assertEqual(Decimal(str(order_total)), Decimal("100.00"))
        self.assertEqual(payment_count, 3)

    def test_payment_list_filters_pagination_and_detail_include_order(self):
        first = self.record_payment("20.00")
        second = self.record_payment("10.00")
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 201)
        payment_id = first.json()["id"]

        page = self.client.get(
            "/api/v1/payments?page=1&page_size=1",
            headers=self.headers,
        )
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.json()["total"], 2)
        self.assertEqual(len(page.json()["items"]), 1)

        filtered = self.client.get(
            f"/api/v1/payments?order_id={self.order_id}&payment_status=BERHASIL",
            headers=self.headers,
        )
        self.assertEqual(filtered.json()["total"], 2)
        by_date = self.client.get(
            "/api/v1/payments?date_from=2000-01-01T00:00:00",
            headers=self.headers,
        )
        self.assertEqual(by_date.json()["total"], 2)

        detail = self.client.get(
            f"/api/v1/payments/{payment_id}",
            headers=self.headers,
        )
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["order"]["order_code"], "ORD-PAY-TEST")
        self.assertEqual(
            self.client.get(
                "/api/v1/payments/99999",
                headers=self.headers,
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(
                "/api/v1/orders/99999/payments",
                headers=self.headers,
            ).status_code,
            404,
        )

    def test_rejects_invalid_amount_overpayment_missing_order_and_final_orders(self):
        self.assertEqual(self.record_payment("0").status_code, 422)
        self.assertEqual(self.record_payment("-1").status_code, 422)
        status_override = self.client.post(
            f"/api/v1/orders/{self.order_id}/payments",
            headers=self.headers,
            json={
                "amount": "1.00",
                "payment_method": "CASH",
                "payment_status": "GAGAL",
            },
        )
        self.assertEqual(status_override.status_code, 422)
        self.assertEqual(
            self.record_payment("100.01").status_code,
            409,
        )
        self.assertEqual(
            self.record_payment("1.00", order_id=99999).status_code,
            404,
        )

        for final_status in ("Selesai", "Dibatalkan"):
            with self.session_factory() as db:
                db.get(Order, self.order_id).status = final_status
                db.commit()
            response = self.record_payment("1.00")
            self.assertEqual(response.status_code, 409)

        with self.session_factory() as db:
            db.get(Order, self.order_id).status = "Menunggu"
            db.commit()

    def test_failed_and_cancelled_payments_do_not_count_as_successful(self):
        first = self.record_payment("30.00")
        second = self.record_payment("20.00")
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 201)

        failed = self.client.patch(
            f"/api/v1/payments/{first.json()['id']}/status",
            headers=self.headers,
            json={"payment_status": "GAGAL"},
        )
        cancelled = self.client.patch(
            f"/api/v1/payments/{second.json()['id']}/status",
            headers=self.headers,
            json={"payment_status": "DIBATALKAN"},
        )
        self.assertEqual(failed.status_code, 200)
        self.assertEqual(cancelled.status_code, 200)

        history = self.client.get(
            f"/api/v1/orders/{self.order_id}/payments",
            headers=self.headers,
        ).json()
        self.assertEqual(Decimal(history["total_paid"]), Decimal("0.00"))
        self.assertEqual(Decimal(history["remaining_balance"]), Decimal("100.00"))

        with self.engine.connect() as connection:
            payment_count = connection.scalar(
                text("SELECT COUNT(*) FROM payments WHERE order_id = :order_id"),
                {"order_id": self.order_id},
            )
        self.assertEqual(payment_count, 2)

    def test_rejects_unknown_status_and_status_change_that_overpays(self):
        with self.session_factory() as db:
            db.add_all(
                [
                    Payment(
                        order_id=self.order_id,
                        amount=Decimal("80.00"),
                        payment_method="CASH",
                        payment_status="BERHASIL",
                    ),
                    Payment(
                        order_id=self.order_id,
                        amount=Decimal("30.00"),
                        payment_method="CASH",
                        payment_status="MENUNGGU",
                    ),
                ]
            )
            db.commit()
            pending_payment_id = db.scalar(
                text(
                    "SELECT id FROM payments "
                    "WHERE order_id = :order_id AND payment_status = 'MENUNGGU'"
                ),
                {"order_id": self.order_id},
            )

        invalid = self.client.patch(
            f"/api/v1/payments/{pending_payment_id}/status",
            headers=self.headers,
            json={"payment_status": "UNKNOWN"},
        )
        self.assertEqual(invalid.status_code, 422)
        overpaid = self.client.patch(
            f"/api/v1/payments/{pending_payment_id}/status",
            headers=self.headers,
            json={"payment_status": "BERHASIL"},
        )
        self.assertEqual(overpaid.status_code, 409)

        history = self.client.get(
            f"/api/v1/orders/{self.order_id}/payments",
            headers=self.headers,
        ).json()
        self.assertEqual(Decimal(history["total_paid"]), Decimal("80.00"))
        self.assertEqual(Decimal(history["remaining_balance"]), Decimal("20.00"))

    def test_payment_insert_failure_rolls_back(self):
        failed = self.record_payment("13.37")
        self.assertEqual(failed.status_code, 409)
        with self.engine.connect() as connection:
            payment_count = connection.scalar(
                text(
                    "SELECT COUNT(*) FROM payments "
                    "WHERE order_id = :order_id AND amount = 13.37"
                ),
                {"order_id": self.order_id},
            )
        self.assertEqual(payment_count, 0)


if __name__ == "__main__":
    unittest.main()
