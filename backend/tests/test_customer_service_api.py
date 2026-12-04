import unittest
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database.session import get_db
from app.main import app
from app.models import Admin
from app.utils.security import create_access_token


TABLE_DDL = (
    """
    CREATE TABLE admins (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name VARCHAR(100) COLLATE utf8mb4_unicode_ci NOT NULL,
        email VARCHAR(150) COLLATE utf8mb4_unicode_ci NOT NULL UNIQUE,
        password VARCHAR(255) COLLATE utf8mb4_unicode_ci NOT NULL,
        is_active BOOLEAN NOT NULL DEFAULT 1,
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    CREATE TABLE customers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name VARCHAR(150) COLLATE utf8mb4_unicode_ci NOT NULL,
        phone VARCHAR(20) COLLATE utf8mb4_unicode_ci,
        address TEXT COLLATE utf8mb4_unicode_ci,
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    CREATE TABLE services (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        service_name VARCHAR(100) COLLATE utf8mb4_unicode_ci NOT NULL UNIQUE,
        price NUMERIC(12, 2) NOT NULL CHECK (price >= 0),
        unit VARCHAR(20) COLLATE utf8mb4_unicode_ci NOT NULL DEFAULT 'kg',
        estimated_days INTEGER NOT NULL DEFAULT 1 CHECK (estimated_days >= 0),
        is_active BOOLEAN NOT NULL DEFAULT 1,
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    CREATE TABLE orders (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_code VARCHAR(30) NOT NULL,
        customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE RESTRICT,
        admin_id INTEGER,
        telegram_user_id INTEGER,
        order_date DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        estimated_completion DATETIME,
        subtotal NUMERIC(12, 2) NOT NULL DEFAULT 0,
        discount_amount NUMERIC(12, 2) NOT NULL DEFAULT 0,
        total_amount NUMERIC(12, 2) NOT NULL DEFAULT 0,
        status VARCHAR(30) NOT NULL DEFAULT 'Menunggu',
        notes TEXT,
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    CREATE TABLE order_details (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        service_id INTEGER NOT NULL REFERENCES services(id) ON DELETE RESTRICT,
        unit_price NUMERIC(12, 2) NOT NULL
    )
    """,
)


class CustomerServiceApiTests(unittest.TestCase):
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

        self.session_factory = sessionmaker(
            bind=self.engine,
            autoflush=False,
            expire_on_commit=False,
        )

        with self.session_factory() as db:
            admin = Admin(
                name="API Test Admin",
                email="api-test@example.invalid",
                password="test-only-hash",
                is_active=True,
            )
            db.add(admin)
            db.commit()
            admin_id = admin.id

        def override_get_db():
            with self.session_factory() as db:
                yield db

        app.dependency_overrides[get_db] = override_get_db
        self.client = TestClient(app)
        self.headers = {
            "Authorization": f"Bearer {create_access_token(admin_id)}",
        }

    def tearDown(self):
        self.client.close()
        app.dependency_overrides.clear()
        self.engine.dispose()

    def test_customer_auth_crud_search_pagination_and_order_delete_conflict(self):
        unauthorized = self.client.get("/api/v1/customers")
        self.assertEqual(unauthorized.status_code, 401)
        self.assertEqual(
            self.client.get("/api/v1/services").status_code,
            401,
        )
        self.assertEqual(
            self.client.get(
                "/api/v1/customers",
                headers={"Authorization": "Bearer invalid-token"},
            ).status_code,
            401,
        )
        self.assertEqual(
            self.client.get("/api/v1/customers", headers=self.headers).status_code,
            200,
        )

        created = []
        for name, phone in (
            ("Ayu Putri", "0811000001"),
            ("Budi Santoso", "0811000002"),
            ("Citra Dewi", "0811000003"),
        ):
            response = self.client.post(
                "/api/v1/customers",
                headers=self.headers,
                json={"name": name, "phone": phone},
            )
            self.assertEqual(response.status_code, 201)
            created.append(response.json())

        page = self.client.get(
            "/api/v1/customers?page=1&page_size=1",
            headers=self.headers,
        )
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.json()["total"], 3)
        self.assertEqual(len(page.json()["items"]), 1)

        by_name = self.client.get(
            "/api/v1/customers?search=ayu",
            headers=self.headers,
        )
        self.assertEqual(by_name.json()["total"], 1)
        self.assertEqual(by_name.json()["items"][0]["name"], "Ayu Putri")
        by_phone = self.client.get(
            "/api/v1/customers?search=0811000002",
            headers=self.headers,
        )
        self.assertEqual(by_phone.json()["total"], 1)

        customer_id = created[0]["id"]
        detail = self.client.get(
            f"/api/v1/customers/{customer_id}",
            headers=self.headers,
        )
        self.assertEqual(detail.status_code, 200)
        updated = self.client.patch(
            f"/api/v1/customers/{customer_id}",
            headers=self.headers,
            json={"address": "Jl. Contoh"},
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json()["address"], "Jl. Contoh")

        missing_id = 99999
        self.assertEqual(
            self.client.get(
                f"/api/v1/customers/{missing_id}",
                headers=self.headers,
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.patch(
                f"/api/v1/customers/{missing_id}",
                headers=self.headers,
                json={"name": "Tidak ada"},
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.delete(
                f"/api/v1/customers/{missing_id}",
                headers=self.headers,
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.delete(
                f"/api/v1/customers/{customer_id}",
                headers=self.headers,
            ).status_code,
            204,
        )

        protected_customer_id = created[1]["id"]
        with self.engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO orders (order_code, customer_id) "
                    "VALUES (:order_code, :customer_id)"
                ),
                {
                    "order_code": "TEST-ORDER",
                    "customer_id": protected_customer_id,
                },
            )
        blocked_delete = self.client.delete(
            f"/api/v1/customers/{protected_customer_id}",
            headers=self.headers,
        )
        self.assertEqual(blocked_delete.status_code, 409)

    def test_service_crud_constraints_pagination_and_snapshot_preservation(self):
        first = self.client.post(
            "/api/v1/services",
            headers=self.headers,
            json={
                "service_name": "Cuci Kering",
                "price": "12000.00",
                "estimated_days": 2,
            },
        )
        second = self.client.post(
            "/api/v1/services",
            headers=self.headers,
            json={
                "service_name": "Setrika",
                "price": "8000.00",
            },
        )
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 201)

        duplicate = self.client.post(
            "/api/v1/services",
            headers=self.headers,
            json={
                "service_name": "cuci kering",
                "price": "15000.00",
            },
        )
        self.assertEqual(duplicate.status_code, 409)
        duplicate_update = self.client.patch(
            f"/api/v1/services/{second.json()['id']}",
            headers=self.headers,
            json={"service_name": "Cuci Kering"},
        )
        self.assertEqual(duplicate_update.status_code, 409)

        page = self.client.get(
            "/api/v1/services?page=1&page_size=1",
            headers=self.headers,
        )
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.json()["total"], 2)
        self.assertEqual(len(page.json()["items"]), 1)

        found = self.client.get(
            "/api/v1/services?search=kering&is_active=true",
            headers=self.headers,
        )
        self.assertEqual(found.json()["total"], 1)
        service_id = first.json()["id"]
        detail = self.client.get(
            f"/api/v1/services/{service_id}",
            headers=self.headers,
        )
        self.assertEqual(detail.status_code, 200)

        with self.engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO order_details (service_id, unit_price) "
                    "VALUES (:service_id, :unit_price)"
                ),
                {"service_id": service_id, "unit_price": "12000.00"},
            )

        updated = self.client.patch(
            f"/api/v1/services/{service_id}",
            headers=self.headers,
            json={"price": "13500.00"},
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(Decimal(updated.json()["price"]), Decimal("13500.00"))

        deactivated = self.client.delete(
            f"/api/v1/services/{service_id}",
            headers=self.headers,
        )
        self.assertEqual(deactivated.status_code, 200)
        self.assertFalse(deactivated.json()["is_active"])
        inactive = self.client.get(
            "/api/v1/services?is_active=false",
            headers=self.headers,
        )
        self.assertEqual(inactive.json()["total"], 1)
        active = self.client.get(
            "/api/v1/services?is_active=true",
            headers=self.headers,
        )
        self.assertEqual(active.json()["total"], 1)

        with self.engine.connect() as connection:
            snapshot = connection.scalar(
                text(
                    "SELECT unit_price FROM order_details "
                    "WHERE service_id = :service_id"
                ),
                {"service_id": service_id},
            )
        self.assertEqual(Decimal(str(snapshot)), Decimal("12000.00"))

        self.assertEqual(
            self.client.post(
                "/api/v1/services",
                headers=self.headers,
                json={"service_name": "Invalid", "price": "-1"},
            ).status_code,
            422,
        )
        self.assertEqual(
            self.client.post(
                "/api/v1/services",
                headers=self.headers,
                json={
                    "service_name": "Invalid Days",
                    "price": "1.00",
                    "estimated_days": -1,
                },
            ).status_code,
            422,
        )
        self.assertEqual(
            self.client.patch(
                "/api/v1/services/99999",
                headers=self.headers,
                json={"service_name": "Missing"},
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.delete(
                "/api/v1/services/99999",
                headers=self.headers,
            ).status_code,
            404,
        )


if __name__ == "__main__":
    unittest.main()
