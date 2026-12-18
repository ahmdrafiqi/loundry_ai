import unittest
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database.session import get_db
from app.main import app
from app.models import Admin, Customer, Service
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
        name VARCHAR(150) COLLATE utf8mb4_unicode_ci NOT NULL,
        phone VARCHAR(20),
        address TEXT,
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    CREATE TABLE services (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        service_name VARCHAR(100) COLLATE utf8mb4_unicode_ci NOT NULL UNIQUE,
        price NUMERIC(12, 2) NOT NULL CHECK (price >= 0),
        unit VARCHAR(20) NOT NULL DEFAULT 'kg',
        estimated_days INTEGER NOT NULL DEFAULT 1,
        is_active BOOLEAN NOT NULL DEFAULT 1,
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
        ),
        CHECK (
            subtotal >= 0 AND discount_amount >= 0 AND total_amount >= 0
            AND discount_amount <= subtotal
        )
    )
    """,
    """
    CREATE TABLE order_details (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE RESTRICT,
        service_id INTEGER NOT NULL REFERENCES services(id) ON DELETE RESTRICT,
        quantity NUMERIC(10, 2) NOT NULL CHECK (quantity > 0),
        unit_price NUMERIC(12, 2) NOT NULL CHECK (unit_price >= 0),
        subtotal NUMERIC(12, 2) NOT NULL CHECK (subtotal >= 0),
        description TEXT
    )
    """,
    """
    CREATE TABLE payments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE RESTRICT,
        amount NUMERIC(12, 2) NOT NULL,
        payment_status VARCHAR(20) NOT NULL DEFAULT 'BERHASIL'
    )
    """,
    """
    CREATE TABLE promotions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        admin_id INTEGER NOT NULL REFERENCES admins(id),
        promo_name VARCHAR(100) NOT NULL,
        promo_code VARCHAR(30) NOT NULL UNIQUE,
        description TEXT,
        discount_type VARCHAR(20) NOT NULL,
        discount_value NUMERIC(12, 2) NOT NULL,
        minimum_transaction NUMERIC(12, 2) NOT NULL DEFAULT 0,
        maximum_discount NUMERIC(12, 2),
        start_date DATETIME NOT NULL,
        end_date DATETIME NOT NULL,
        usage_limit INTEGER,
        is_active BOOLEAN NOT NULL DEFAULT 1,
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    CREATE TABLE promo_redemptions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        promotion_id INTEGER NOT NULL REFERENCES promotions(id),
        order_id INTEGER NOT NULL UNIQUE REFERENCES orders(id),
        discount_amount NUMERIC(12, 2) NOT NULL,
        redeemed_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """,
)


class OrderApiTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite+pysqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )

        @event.listens_for(self.engine, "connect")
        def configure_sqlite(connection, _record):
            connection.create_collation(
                "utf8mb4_unicode_ci",
                lambda left, right: (left.casefold() > right.casefold())
                - (left.casefold() < right.casefold()),
            )
            connection.execute("PRAGMA foreign_keys=ON")

        with self.engine.begin() as connection:
            for statement in TABLE_DDL:
                connection.exec_driver_sql(statement)
            connection.exec_driver_sql(
                """
                CREATE TRIGGER reject_test_order_detail
                BEFORE INSERT ON order_details
                WHEN NEW.service_id = 999
                BEGIN
                    SELECT RAISE(ABORT, 'injected detail failure');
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
                name="Order Test Admin",
                email="order-test@example.invalid",
                password="test-only-hash",
                is_active=True,
            )
            customer = Customer(name="Rani Pelanggan", phone="08120000001")
            regular_service = Service(
                service_name="Cuci Normal",
                price=Decimal("10.25"),
                unit="kg",
                estimated_days=1,
                is_active=True,
            )
            second_service = Service(
                service_name="Setrika Normal",
                price=Decimal("7.00"),
                unit="kg",
                estimated_days=1,
                is_active=True,
            )
            inactive_service = Service(
                service_name="Layanan Nonaktif",
                price=Decimal("15.00"),
                unit="kg",
                estimated_days=1,
                is_active=False,
            )
            failing_service = Service(
                id=999,
                service_name="Layanan Test Gagal",
                price=Decimal("5.00"),
                unit="kg",
                estimated_days=1,
                is_active=True,
            )
            db.add_all(
                [
                    admin,
                    customer,
                    regular_service,
                    second_service,
                    inactive_service,
                    failing_service,
                ]
            )
            db.commit()
            self.admin_id = admin.id
            self.customer_id = customer.id
            self.service_id = regular_service.id
            self.second_service_id = second_service.id
            self.inactive_service_id = inactive_service.id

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

    def create_order(self, order_code, details=None, customer_id=None):
        return self.client.post(
            "/api/v1/orders",
            headers=self.headers,
            json={
                "order_code": order_code,
                "customer_id": customer_id or self.customer_id,
                "details": details
                if details is not None
                else [{"service_id": self.service_id, "quantity": "2.00"}],
            },
        )

    def test_create_single_detail_uses_database_price_and_creates_no_payment(self):
        self.assertEqual(self.client.get("/api/v1/orders").status_code, 401)
        created = self.create_order("ORD-TEST-001")
        self.assertEqual(created.status_code, 201)
        body = created.json()
        self.assertEqual(body["customer"]["name"], "Rani Pelanggan")
        self.assertEqual(len(body["details"]), 1)
        self.assertEqual(body["details"][0]["service"]["service_name"], "Cuci Normal")
        self.assertEqual(Decimal(body["details"][0]["unit_price"]), Decimal("10.25"))
        self.assertEqual(Decimal(body["details"][0]["subtotal"]), Decimal("20.50"))
        self.assertEqual(Decimal(body["subtotal"]), Decimal("20.50"))
        self.assertEqual(Decimal(body["total_amount"]), Decimal("20.50"))
        self.assertEqual(body["status"], "Menunggu")
        self.assertIsNone(body["promo_redemption"])
        self.assertEqual(
            self.create_order("ORD-TEST-001").status_code,
            409,
        )

        with self.engine.connect() as connection:
            payment_count = connection.scalar(
                text("SELECT COUNT(*) FROM payments WHERE order_id = :order_id"),
                {"order_id": body["id"]},
            )
        self.assertEqual(payment_count, 0)

    def test_create_multiple_details_calculates_each_line_and_total(self):
        created = self.create_order(
            "ORD-TEST-002",
            details=[
                {"service_id": self.service_id, "quantity": "1.50"},
                {"service_id": self.second_service_id, "quantity": "2.00"},
            ],
        )
        self.assertEqual(created.status_code, 201)
        body = created.json()
        self.assertEqual(len(body["details"]), 2)
        self.assertEqual(
            [Decimal(line["subtotal"]) for line in body["details"]],
            [Decimal("15.38"), Decimal("14.00")],
        )
        self.assertEqual(Decimal(body["total_amount"]), Decimal("29.38"))

    def test_rejects_empty_details_missing_customer_service_and_inactive_service(self):
        self.assertEqual(
            self.create_order("ORD-EMPTY", details=[]).status_code,
            422,
        )
        self.assertEqual(
            self.create_order("ORD-NO-CUSTOMER", customer_id=99999).status_code,
            404,
        )
        self.assertEqual(
            self.create_order(
                "ORD-NO-SERVICE",
                details=[{"service_id": 99998, "quantity": "1.00"}],
            ).status_code,
            404,
        )
        self.assertEqual(
            self.create_order(
                "ORD-INACTIVE",
                details=[
                    {"service_id": self.inactive_service_id, "quantity": "1.00"}
                ],
            ).status_code,
            409,
        )
        client_price = self.create_order(
            "ORD-CLIENT-PRICE",
            details=[
                {
                    "service_id": self.service_id,
                    "quantity": "1.00",
                    "unit_price": "0.01",
                }
            ],
        )
        self.assertEqual(client_price.status_code, 422)

    def test_list_search_pagination_detail_and_read_only_promotion_information(self):
        first = self.create_order("ORD-TEST-003")
        second = self.create_order("ORD-TEST-004")
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 201)

        page = self.client.get(
            "/api/v1/orders?page=1&page_size=1",
            headers=self.headers,
        )
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.json()["total"], 2)
        self.assertEqual(len(page.json()["items"]), 1)
        self.assertEqual(page.json()["items"][0]["customer"]["name"], "Rani Pelanggan")

        by_code = self.client.get(
            "/api/v1/orders?search=ORD-TEST-003",
            headers=self.headers,
        )
        self.assertEqual(by_code.json()["total"], 1)
        by_customer = self.client.get(
            "/api/v1/orders?search=Rani",
            headers=self.headers,
        )
        self.assertEqual(by_customer.json()["total"], 2)

        order_id = first.json()["id"]
        details = self.client.get(
            f"/api/v1/orders/{order_id}",
            headers=self.headers,
        )
        self.assertEqual(details.status_code, 200)
        self.assertEqual(
            details.json()["details"][0]["service"]["service_name"],
            "Cuci Normal",
        )
        self.assertEqual(
            self.client.get(
                "/api/v1/orders/99999",
                headers=self.headers,
            ).status_code,
            404,
        )

        with self.engine.begin() as connection:
            promotion_id = connection.execute(
                text(
                    """
                    INSERT INTO promotions (
                        admin_id, promo_name, promo_code, discount_type,
                        discount_value, start_date, end_date
                    ) VALUES (
                        :admin_id, 'Promo Uji', 'PROMO-UJI', 'FIXED',
                        2.00, '2026-01-01 00:00:00', '2027-01-01 00:00:00'
                    )
                    """
                ),
                {"admin_id": self.admin_id},
            ).lastrowid
            connection.execute(
                text(
                    """
                    INSERT INTO promo_redemptions (
                        promotion_id, order_id, discount_amount
                    ) VALUES (:promotion_id, :order_id, 2.00)
                    """
                ),
                {"promotion_id": promotion_id, "order_id": order_id},
            )

        detailed_with_promotion = self.client.get(
            f"/api/v1/orders/{order_id}",
            headers=self.headers,
        )
        self.assertEqual(
            detailed_with_promotion.json()["promo_redemption"]["promotion"][
                "promo_code"
            ],
            "PROMO-UJI",
        )

    def test_status_validation_and_detail_failure_rolls_back_order(self):
        created = self.create_order("ORD-TEST-005")
        self.assertEqual(created.status_code, 201)
        order_id = created.json()["id"]

        invalid_status = self.client.patch(
            f"/api/v1/orders/{order_id}/status",
            headers=self.headers,
            json={"status": "Status Tidak Sah"},
        )
        self.assertEqual(invalid_status.status_code, 422)
        valid_status = self.client.patch(
            f"/api/v1/orders/{order_id}/status",
            headers=self.headers,
            json={"status": "Diproses"},
        )
        self.assertEqual(valid_status.status_code, 200)
        self.assertEqual(valid_status.json()["status"], "Diproses")

        failed_create = self.create_order(
            "ORD-ROLLBACK",
            details=[{"service_id": 999, "quantity": "1.00"}],
        )
        self.assertEqual(failed_create.status_code, 409)
        with self.engine.connect() as connection:
            order_count = connection.scalar(
                text("SELECT COUNT(*) FROM orders WHERE order_code = :order_code"),
                {"order_code": "ORD-ROLLBACK"},
            )
        self.assertEqual(order_count, 0)

    def test_status_and_date_filters_are_validated(self):
        created = self.create_order("ORD-TEST-006")
        self.assertEqual(created.status_code, 201)
        filtered = self.client.get(
            "/api/v1/orders?status=Menunggu&date_from=2000-01-01T00:00:00",
            headers=self.headers,
        )
        self.assertEqual(filtered.status_code, 200)
        self.assertEqual(filtered.json()["total"], 1)
        self.assertEqual(
            self.client.get(
                "/api/v1/orders?status=invalid",
                headers=self.headers,
            ).status_code,
            422,
        )
        self.assertEqual(
            self.client.get(
                "/api/v1/orders?date_from=2026-12-01T00:00:00"
                "&date_to=2026-01-01T00:00:00",
                headers=self.headers,
            ).status_code,
            422,
        )


if __name__ == "__main__":
    unittest.main()
