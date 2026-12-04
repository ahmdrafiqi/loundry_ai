import unittest
from datetime import datetime
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database.session import get_db
from app.main import app
from app.models import (
    Admin,
    Customer,
    Order,
    OrderDetail,
    PromoRedemption,
    Service,
)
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
        order_code VARCHAR(30) COLLATE utf8mb4_unicode_ci NOT NULL UNIQUE,
        customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE RESTRICT,
        admin_id INTEGER REFERENCES admins(id) ON DELETE RESTRICT,
        telegram_user_id INTEGER,
        order_date DATETIME NOT NULL,
        estimated_completion DATETIME,
        subtotal NUMERIC(12, 2) NOT NULL DEFAULT 0,
        discount_amount NUMERIC(12, 2) NOT NULL DEFAULT 0,
        total_amount NUMERIC(12, 2) NOT NULL DEFAULT 0,
        status VARCHAR(30) COLLATE utf8mb4_unicode_ci NOT NULL DEFAULT 'Menunggu',
        notes TEXT COLLATE utf8mb4_unicode_ci,
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        CHECK (
            (admin_id IS NOT NULL AND telegram_user_id IS NULL) OR
            (admin_id IS NULL AND telegram_user_id IS NOT NULL)
        )
    )
    """,
    """
    CREATE TABLE order_details (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE RESTRICT,
        service_id INTEGER NOT NULL REFERENCES services(id) ON DELETE RESTRICT,
        quantity NUMERIC(10, 2) NOT NULL CHECK (quantity > 0),
        unit_price NUMERIC(12, 2) NOT NULL,
        subtotal NUMERIC(12, 2) NOT NULL,
        description TEXT
    )
    """,
    """
    CREATE TABLE promotions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        admin_id INTEGER NOT NULL REFERENCES admins(id) ON DELETE RESTRICT,
        promo_name VARCHAR(100) COLLATE utf8mb4_unicode_ci NOT NULL,
        promo_code VARCHAR(30) COLLATE utf8mb4_unicode_ci NOT NULL UNIQUE,
        description TEXT COLLATE utf8mb4_unicode_ci,
        discount_type VARCHAR(20) COLLATE utf8mb4_unicode_ci NOT NULL
            CHECK (discount_type IN ('PERCENTAGE', 'FIXED')),
        discount_value NUMERIC(12, 2) NOT NULL
            CHECK (
                discount_value > 0
                AND (discount_type <> 'PERCENTAGE' OR discount_value <= 100)
            ),
        minimum_transaction NUMERIC(12, 2) NOT NULL DEFAULT 0
            CHECK (minimum_transaction >= 0),
        maximum_discount NUMERIC(12, 2)
            CHECK (maximum_discount IS NULL OR maximum_discount > 0),
        start_date DATETIME NOT NULL,
        end_date DATETIME NOT NULL CHECK (end_date > start_date),
        usage_limit INTEGER CHECK (usage_limit IS NULL OR usage_limit > 0),
        is_active BOOLEAN NOT NULL DEFAULT 1,
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    CREATE TABLE promotion_services (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        promotion_id INTEGER NOT NULL
            REFERENCES promotions(id) ON DELETE RESTRICT,
        service_id INTEGER NOT NULL
            REFERENCES services(id) ON DELETE RESTRICT,
        UNIQUE (promotion_id, service_id)
    )
    """,
    """
    CREATE TABLE promo_redemptions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        promotion_id INTEGER NOT NULL
            REFERENCES promotions(id) ON DELETE RESTRICT,
        order_id INTEGER NOT NULL UNIQUE
            REFERENCES orders(id) ON DELETE RESTRICT,
        discount_amount NUMERIC(12, 2) NOT NULL
            CHECK (discount_amount >= 0),
        redeemed_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """,
)


class PromotionApiTests(unittest.TestCase):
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
                CREATE TRIGGER reject_test_promotion_service
                BEFORE INSERT ON promotion_services
                WHEN NEW.service_id = 4
                BEGIN
                    SELECT RAISE(ABORT, 'injected relation failure');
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
                name="Promotion Test Admin",
                email="promotion-test@example.invalid",
                password="test-only-hash",
                is_active=True,
            )
            customer = Customer(name="Test Promotion Customer")
            service_one = Service(
                service_name="Wash",
                price=Decimal("10.00"),
                unit="kg",
                estimated_days=1,
                is_active=True,
            )
            service_two = Service(
                service_name="Iron",
                price=Decimal("20.00"),
                unit="kg",
                estimated_days=1,
                is_active=True,
            )
            service_three = Service(
                service_name="Dry Clean",
                price=Decimal("30.00"),
                unit="item",
                estimated_days=2,
                is_active=True,
            )
            service_four = Service(
                service_name="Special Care",
                price=Decimal("40.00"),
                unit="item",
                estimated_days=3,
                is_active=True,
            )
            db.add_all(
                [
                    admin,
                    customer,
                    service_one,
                    service_two,
                    service_three,
                    service_four,
                ]
            )
            db.flush()
            order = Order(
                order_code="ORD-PROMO-001",
                customer_id=customer.id,
                admin_id=admin.id,
                telegram_user_id=None,
                order_date=datetime(2026, 12, 4, 10, 0, 0),
                subtotal=Decimal("100.00"),
                discount_amount=Decimal("0.00"),
                total_amount=Decimal("100.00"),
                status="Menunggu",
            )
            order.details = [
                OrderDetail(
                    service_id=service_one.id,
                    quantity=Decimal("4.00"),
                    unit_price=Decimal("10.00"),
                    subtotal=Decimal("40.00"),
                ),
                OrderDetail(
                    service_id=service_two.id,
                    quantity=Decimal("3.00"),
                    unit_price=Decimal("20.00"),
                    subtotal=Decimal("60.00"),
                ),
            ]
            db.add(order)
            db.commit()
            self.admin_id = admin.id
            self.order_id = order.id
            self.service_one_id = service_one.id
            self.service_two_id = service_two.id
            self.service_three_id = service_three.id
            self.service_four_id = service_four.id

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

    def promotion_body(self, **overrides):
        body = {
            "promo_name": "Weekend Discount",
            "promo_code": "WEEKEND",
            "description": "Test promotion",
            "discount_type": "PERCENTAGE",
            "discount_value": "20.00",
            "minimum_transaction": "0.00",
            "maximum_discount": None,
            "start_date": "2026-12-01T00:00:00",
            "end_date": "2026-12-10T23:59:59",
            "usage_limit": None,
            "is_active": True,
            "service_ids": [],
        }
        body.update(overrides)
        return body

    def create_promotion(self, **overrides):
        return self.client.post(
            "/api/v1/promotions",
            headers=self.headers,
            json=self.promotion_body(**overrides),
        )

    def add_order(self, order_code):
        with self.session_factory() as db:
            customer = Customer(name=f"Customer {order_code}")
            db.add(customer)
            db.flush()
            order = Order(
                order_code=order_code,
                customer_id=customer.id,
                admin_id=self.admin_id,
                telegram_user_id=None,
                order_date=datetime(2026, 12, 4, 10, 0, 0),
                subtotal=Decimal("100.00"),
                discount_amount=Decimal("0.00"),
                total_amount=Decimal("100.00"),
                status="Menunggu",
            )
            db.add(order)
            db.commit()
            return order.id

    def add_redemption(self, promotion_id, order_id, amount="1.00"):
        with self.session_factory() as db:
            db.add(
                PromoRedemption(
                    promotion_id=promotion_id,
                    order_id=order_id,
                    discount_amount=Decimal(amount),
                )
            )
            db.commit()

    def validate(self, promotion_id, order_id=None):
        return self.client.post(
            "/api/v1/promotions/validate",
            headers=self.headers,
            json={
                "promotion_id": promotion_id,
                "order_id": order_id or self.order_id,
            },
        )

    def test_promotion_crud_search_filters_and_partial_patch(self):
        self.assertEqual(self.client.get("/api/v1/promotions").status_code, 401)
        created = self.create_promotion(service_ids=[self.service_one_id])
        self.assertEqual(created.status_code, 201)
        self.assertEqual(created.json()["admin_id"], self.admin_id)
        self.assertEqual(
            [service["id"] for service in created.json()["services"]],
            [self.service_one_id],
        )
        promotion_id = created.json()["id"]
        duplicate_code = self.create_promotion(promo_code="WEEKEND")
        self.assertEqual(duplicate_code.status_code, 409)

        inactive = self.create_promotion(
            promo_name="Inactive offer",
            promo_code="INACTIVE",
            is_active=False,
        )
        self.assertEqual(inactive.status_code, 201)

        page = self.client.get(
            "/api/v1/promotions?page=1&page_size=1&search=WEEK"
            "&is_active=true&date_from=2026-12-04T00:00:00"
            "&date_to=2026-12-05T00:00:00",
            headers=self.headers,
        )
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.json()["total"], 1)
        self.assertEqual(page.json()["items"][0]["id"], promotion_id)

        detail = self.client.get(
            f"/api/v1/promotions/{promotion_id}",
            headers=self.headers,
        )
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["promo_code"], "WEEKEND")
        self.assertEqual(len(detail.json()["services"]), 1)

        patched = self.client.patch(
            f"/api/v1/promotions/{promotion_id}",
            headers=self.headers,
            json={"description": "Updated description"},
        )
        self.assertEqual(patched.status_code, 200)
        self.assertEqual(patched.json()["promo_name"], "Weekend Discount")
        self.assertEqual(patched.json()["description"], "Updated description")
        self.assertEqual(len(patched.json()["services"]), 1)

        invalid_period_update = self.client.patch(
            f"/api/v1/promotions/{promotion_id}",
            headers=self.headers,
            json={"start_date": "2026-12-11T00:00:00"},
        )
        self.assertEqual(invalid_period_update.status_code, 422)

        promotion_with_services_deleted = self.client.delete(
            f"/api/v1/promotions/{promotion_id}",
            headers=self.headers,
        )
        self.assertEqual(promotion_with_services_deleted.status_code, 204)
        deleted = self.client.delete(
            f"/api/v1/promotions/{inactive.json()['id']}",
            headers=self.headers,
        )
        self.assertEqual(deleted.status_code, 204)

    def test_rejects_invalid_discount_period_and_service_ids(self):
        invalid_cases = (
            {"start_date": "2026-12-11T00:00:00"},
            {"discount_value": "0"},
            {"discount_value": "100.01"},
            {"minimum_transaction": "-1"},
            {"usage_limit": "0"},
            {"service_ids": [self.service_one_id, self.service_one_id]},
        )
        for index, values in enumerate(invalid_cases):
            body = self.promotion_body(**values)
            if values == {"start_date": "2026-12-11T00:00:00"}:
                body["end_date"] = "2026-12-10T23:59:59"
            body["promo_code"] = f"INVALID-{index}"
            response = self.client.post(
                "/api/v1/promotions",
                headers=self.headers,
                json=body,
            )
            self.assertEqual(response.status_code, 422)

        missing_service = self.create_promotion(
            promo_code="MISSING-SVC",
            service_ids=[99999],
        )
        self.assertEqual(missing_service.status_code, 404)

        with self.session_factory() as db:
            inactive_service = db.get(Service, self.service_two_id)
            inactive_service.is_active = False
            db.commit()
        inactive_service_response = self.create_promotion(
            promo_code="INACTIVE-SVC",
            service_ids=[self.service_two_id],
        )
        self.assertEqual(inactive_service_response.status_code, 409)

    def test_validate_active_period_minimum_service_cap_and_no_mutation(self):
        created = self.create_promotion(
            service_ids=[self.service_one_id],
            minimum_transaction="90.00",
            maximum_discount="5.00",
        )
        self.assertEqual(created.status_code, 201)
        promotion_id = created.json()["id"]

        result = self.validate(promotion_id)
        self.assertEqual(result.status_code, 200)
        self.assertTrue(result.json()["valid"])
        self.assertIsNone(result.json()["reason"])
        preview = result.json()["discount_preview"]
        self.assertEqual(preview["discount_type"], "PERCENTAGE")
        self.assertEqual(Decimal(preview["eligible_subtotal"]), Decimal("40.00"))
        self.assertEqual(Decimal(preview["discount_amount"]), Decimal("5.00"))

        out_of_period = self.create_promotion(
            promo_code="OUT-OF-PERIOD",
            start_date="2026-12-05T00:00:00",
            end_date="2026-12-10T00:00:00",
        )
        self.assertEqual(out_of_period.status_code, 201)
        period_result = self.validate(out_of_period.json()["id"])
        self.assertFalse(period_result.json()["valid"])
        self.assertIn("period", period_result.json()["reason"])

        inactive = self.create_promotion(
            promo_code="INACTIVE-PROMO",
            is_active=False,
        )
        inactive_result = self.validate(inactive.json()["id"])
        self.assertFalse(inactive_result.json()["valid"])
        self.assertIn("inactive", inactive_result.json()["reason"])

        minimum = self.create_promotion(
            promo_code="MINIMUM",
            minimum_transaction="100.01",
        )
        minimum_result = self.validate(minimum.json()["id"])
        self.assertFalse(minimum_result.json()["valid"])
        self.assertIn("minimum", minimum_result.json()["reason"])

        no_match = self.create_promotion(
            promo_code="NO-MATCH",
            service_ids=[self.service_three_id],
        )
        no_match_result = self.validate(no_match.json()["id"])
        self.assertFalse(no_match_result.json()["valid"])
        self.assertIn("eligible", no_match_result.json()["reason"])

        with self.engine.connect() as connection:
            order_values = connection.execute(
                text(
                    "SELECT subtotal, discount_amount, total_amount "
                    "FROM orders WHERE id = :order_id"
                ),
                {"order_id": self.order_id},
            ).one()
            redemption_count = connection.scalar(
                text(
                    "SELECT COUNT(*) FROM promo_redemptions "
                    "WHERE order_id = :order_id"
                ),
                {"order_id": self.order_id},
            )
        self.assertEqual(
            tuple(Decimal(str(value)) for value in order_values),
            (Decimal("100.00"), Decimal("0.00"), Decimal("100.00")),
        )
        self.assertEqual(redemption_count, 0)

    def test_validation_checks_usage_limit_and_order_redemption(self):
        limited = self.create_promotion(
            promo_code="LIMITED",
            usage_limit=1,
        )
        other_order_id = self.add_order("ORD-PROMO-002")
        self.add_redemption(limited.json()["id"], other_order_id)
        limit_result = self.validate(limited.json()["id"])
        self.assertFalse(limit_result.json()["valid"])
        self.assertIn("usage limit", limit_result.json()["reason"])

        already_used = self.create_promotion(promo_code="USED")
        self.add_redemption(already_used.json()["id"], self.order_id)
        used_result = self.validate(already_used.json()["id"])
        self.assertFalse(used_result.json()["valid"])
        self.assertIn("already has", used_result.json()["reason"])

    def test_fixed_discount_service_updates_redemption_history_and_delete_guard(self):
        created = self.create_promotion(
            promo_code="FIXED",
            discount_type="FIXED",
            discount_value="75.00",
            service_ids=[self.service_one_id],
        )
        promotion_id = created.json()["id"]
        result = self.validate(promotion_id)
        self.assertTrue(result.json()["valid"])
        self.assertEqual(
            Decimal(result.json()["discount_preview"]["discount_amount"]),
            Decimal("40.00"),
        )

        replacement = self.client.patch(
            f"/api/v1/promotions/{promotion_id}",
            headers=self.headers,
            json={"service_ids": [self.service_two_id]},
        )
        self.assertEqual(replacement.status_code, 200)
        self.assertEqual(
            [service["id"] for service in replacement.json()["services"]],
            [self.service_two_id],
        )
        self.assertEqual(replacement.json()["promo_code"], "FIXED")

        self.add_redemption(promotion_id, self.order_id, amount="40.00")
        updated_after_redemption = self.client.patch(
            f"/api/v1/promotions/{promotion_id}",
            headers=self.headers,
            json={"discount_value": "15.00"},
        )
        self.assertEqual(updated_after_redemption.status_code, 200)

        history_before_delete = self.client.get(
            f"/api/v1/promotions/{promotion_id}/redemptions",
            headers=self.headers,
        )
        self.assertEqual(
            Decimal(
                history_before_delete.json()["items"][0]["discount_amount"]
            ),
            Decimal("40.00"),
        )
        delete_response = self.client.delete(
            f"/api/v1/promotions/{promotion_id}",
            headers=self.headers,
        )
        self.assertEqual(delete_response.status_code, 409)

        history = self.client.get(
            f"/api/v1/promotions/{promotion_id}/redemptions?page=1&page_size=1",
            headers=self.headers,
        )
        self.assertEqual(history.status_code, 200)
        self.assertEqual(history.json()["total"], 1)
        self.assertEqual(
            history.json()["items"][0]["order"]["order_code"],
            "ORD-PROMO-001",
        )

    def test_promotion_and_service_creation_rollback_together(self):
        failed = self.create_promotion(
            promo_code="ROLLBACK",
            service_ids=[self.service_four_id],
        )
        self.assertEqual(failed.status_code, 409)
        with self.engine.connect() as connection:
            promotion_count = connection.scalar(
                text("SELECT COUNT(*) FROM promotions WHERE promo_code = 'ROLLBACK'")
            )
            relation_count = connection.scalar(
                text(
                    "SELECT COUNT(*) FROM promotion_services "
                    "WHERE service_id = :service_id"
                ),
                {"service_id": self.service_four_id},
            )
        self.assertEqual(promotion_count, 0)
        self.assertEqual(relation_count, 0)


if __name__ == "__main__":
    unittest.main()
