import tempfile
import unittest
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.config.settings import settings
from app.database.session import get_db
from app.main import app
from app.models import Admin, Customer, Order
from app.services.receipt_pdf import ReceiptPdfError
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
    CREATE TABLE services (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        service_name VARCHAR(100) NOT NULL UNIQUE,
        price NUMERIC(12, 2) NOT NULL DEFAULT 0,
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
        status VARCHAR(30) NOT NULL DEFAULT 'Menunggu',
        notes TEXT,
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    CREATE TABLE order_details (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE RESTRICT,
        service_id INTEGER NOT NULL REFERENCES services(id) ON DELETE RESTRICT,
        quantity NUMERIC(10, 2) NOT NULL,
        unit_price NUMERIC(12, 2) NOT NULL,
        subtotal NUMERIC(12, 2) NOT NULL,
        description TEXT
    )
    """,
    """
    CREATE TABLE payments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE RESTRICT,
        amount NUMERIC(12, 2) NOT NULL,
        payment_method VARCHAR(30) NOT NULL DEFAULT 'CASH',
        payment_status VARCHAR(20) NOT NULL DEFAULT 'BERHASIL',
        payment_date DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        notes TEXT,
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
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
    """
    CREATE TABLE receipts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_id INTEGER NOT NULL UNIQUE REFERENCES orders(id) ON DELETE RESTRICT,
        receipt_number VARCHAR(30) NOT NULL UNIQUE,
        pdf_path VARCHAR(255) NOT NULL,
        generated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """,
)


class ReceiptApiTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.storage_dir = Path(self.temporary_directory.name) / "receipts"
        self.previous_storage_dir = settings.receipt_storage_dir
        settings.receipt_storage_dir = self.storage_dir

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
                INSERT INTO admins (name, email, password)
                VALUES ('Receipt Test Admin', 'receipt-test@example.invalid', 'test-hash')
                """
            )
            connection.exec_driver_sql(
                """
                INSERT INTO customers (name, phone)
                VALUES ('Dewi Receipt', '081234567890')
                """
            )
            connection.exec_driver_sql(
                """
                INSERT INTO services (service_name, price, unit)
                VALUES ('Cuci & Setrika', 10000, 'kg')
                """
            )
            connection.exec_driver_sql(
                """
                INSERT INTO orders (
                    order_code, customer_id, admin_id, subtotal, discount_amount,
                    total_amount, status, order_date
                )
                VALUES (
                    'ORD-RECEIPT-001', 1, 1, 15000, 3000, 12000,
                    'Diproses', '2026-03-10 09:00:00'
                )
                """
            )
            connection.exec_driver_sql(
                """
                INSERT INTO order_details (
                    order_id, service_id, quantity, unit_price, subtotal, description
                )
                VALUES (1, 1, 1.5, 10000, 15000, 'Pakaian harian')
                """
            )
            connection.exec_driver_sql(
                """
                INSERT INTO payments (
                    order_id, amount, payment_method, payment_status, payment_date
                )
                VALUES
                    (1, 2500, 'TRANSFER', 'BERHASIL', '2026-03-10 10:00:00'),
                    (1, 1000, 'CASH', 'GAGAL', '2026-03-10 11:00:00')
                """
            )
            connection.exec_driver_sql(
                """
                INSERT INTO promotions (
                    admin_id, promo_name, promo_code, discount_type, discount_value,
                    start_date, end_date
                )
                VALUES (
                    1, 'Promo Uji', 'TESTPROMO', 'FIXED', 3000,
                    '2026-03-01 00:00:00', '2026-03-31 23:59:59'
                )
                """
            )
            connection.exec_driver_sql(
                """
                INSERT INTO promo_redemptions (promotion_id, order_id, discount_amount)
                VALUES (1, 1, 3000)
                """
            )

        self.session_factory = sessionmaker(
            bind=self.engine,
            autoflush=False,
            expire_on_commit=False,
        )
        with self.session_factory() as db:
            admin = db.get(Admin, 1)
            self.admin_id = admin.id
            self.order_id = 1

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
        settings.receipt_storage_dir = self.previous_storage_dir
        self.temporary_directory.cleanup()

    def create_receipt(self, order_id=None):
        return self.client.post(
            f"/api/v1/orders/{order_id or self.order_id}/receipt",
            headers=self.headers,
        )

    def test_create_receipt_contains_database_transaction_data(self):
        unauthorized = self.client.post(
            f"/api/v1/orders/{self.order_id}/receipt"
        )
        self.assertEqual(unauthorized.status_code, 401)

        response = self.create_receipt()
        self.assertEqual(response.status_code, 201, response.text)
        payload = response.json()
        self.assertEqual(payload["order"]["customer"]["name"], "Dewi Receipt")
        self.assertEqual(payload["order"]["order_code"], "ORD-RECEIPT-001")
        self.assertEqual(payload["pdf_path"], f"{payload['receipt_number']}.pdf")

        pdf_path = self.storage_dir / payload["pdf_path"]
        pdf_bytes = pdf_path.read_bytes()
        self.assertTrue(pdf_bytes.startswith(b"%PDF-"))
        for expected_text in (
            b"Rp 15.000,00",
            b"Rp 3.000,00",
            b"Rp 12.000,00",
            b"Rp 2.500,00",
            b"Rp 1.000,00",
            b"Rp 9.500,00",
            b"TESTPROMO",
            b"BERHASIL",
            b"GAGAL",
        ):
            self.assertIn(expected_text, pdf_bytes)

    def test_missing_order_and_duplicate_receipt_are_rejected(self):
        missing = self.create_receipt(999)
        self.assertEqual(missing.status_code, 404)

        first = self.create_receipt()
        self.assertEqual(first.status_code, 201, first.text)
        original_pdf = (self.storage_dir / first.json()["pdf_path"]).read_bytes()
        second = self.create_receipt()
        self.assertEqual(second.status_code, 409)
        self.assertEqual(
            (self.storage_dir / first.json()["pdf_path"]).read_bytes(),
            original_pdf,
        )

    def test_list_detail_and_download_receipts(self):
        first = self.create_receipt()
        self.assertEqual(first.status_code, 201, first.text)

        with self.session_factory() as db:
            admin = db.get(Admin, self.admin_id)
            customer = db.get(Customer, 1)
            second_order = Order(
                order_code="ORD-RECEIPT-002",
                customer_id=customer.id,
                admin_id=admin.id,
                subtotal=Decimal("5000.00"),
                discount_amount=Decimal("0.00"),
                total_amount=Decimal("5000.00"),
                status="Menunggu",
            )
            db.add(second_order)
            db.commit()
            second_order_id = second_order.id

        second = self.create_receipt(second_order_id)
        self.assertEqual(second.status_code, 201, second.text)
        first_generated_at = datetime.fromisoformat(first.json()["generated_at"])
        with self.engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE receipts SET generated_at = :generated_at WHERE id = :id"
                ),
                {
                    "generated_at": (
                        first_generated_at + timedelta(days=1)
                    ).strftime("%Y-%m-%d %H:%M:%S"),
                    "id": second.json()["id"],
                },
            )

        listing = self.client.get(
            "/api/v1/receipts?page=1&page_size=1",
            headers=self.headers,
        )
        self.assertEqual(listing.status_code, 200, listing.text)
        self.assertEqual(listing.json()["total"], 2)
        self.assertEqual(listing.json()["page_size"], 1)
        self.assertEqual(len(listing.json()["items"]), 1)

        searched = self.client.get(
            "/api/v1/receipts?search=ORD-RECEIPT-001",
            headers=self.headers,
        )
        self.assertEqual(searched.status_code, 200)
        self.assertEqual(searched.json()["total"], 1)
        generated_at = first.json()["generated_at"]
        date_filtered = self.client.get(
            "/api/v1/receipts",
            headers=self.headers,
            params={
                "date_from": generated_at,
                "date_to": generated_at,
            },
        )
        self.assertEqual(date_filtered.status_code, 200, date_filtered.text)
        self.assertEqual(date_filtered.json()["total"], 1)
        receipt_id = first.json()["id"]

        detail = self.client.get(
            f"/api/v1/receipts/{receipt_id}",
            headers=self.headers,
        )
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["order"]["customer"]["phone"], "081234567890")

        download = self.client.get(
            f"/api/v1/receipts/{receipt_id}/download",
            headers=self.headers,
        )
        self.assertEqual(download.status_code, 200)
        self.assertEqual(download.headers["content-type"], "application/pdf")
        self.assertTrue(download.content.startswith(b"%PDF-"))

    def test_download_rejects_missing_files_and_path_traversal(self):
        response = self.create_receipt()
        self.assertEqual(response.status_code, 201, response.text)
        receipt_id = response.json()["id"]
        receipt_path = self.storage_dir / response.json()["pdf_path"]

        receipt_path.unlink()
        missing = self.client.get(
            f"/api/v1/receipts/{receipt_id}/download",
            headers=self.headers,
        )
        self.assertEqual(missing.status_code, 404)

        receipt_path.write_bytes(b"%PDF-1.4 test")
        outside_path = Path(self.temporary_directory.name) / "outside.pdf"
        outside_path.write_bytes(b"%PDF-1.4 outside")
        with self.engine.begin() as connection:
            connection.execute(
                text("UPDATE receipts SET pdf_path = :path WHERE id = :id"),
                {"path": "..\\outside.pdf", "id": receipt_id},
            )
        traversal = self.client.get(
            f"/api/v1/receipts/{receipt_id}/download",
            headers=self.headers,
        )
        self.assertEqual(traversal.status_code, 404)
        self.assertTrue(outside_path.is_file())

    def test_pdf_or_metadata_failure_leaves_no_receipt_file_or_row(self):
        with patch(
            "app.services.receipt_service.generate_receipt_pdf",
            side_effect=ReceiptPdfError("render failed"),
        ):
            pdf_failure = self.create_receipt()
        self.assertEqual(pdf_failure.status_code, 500)
        self.assertEqual(list(self.storage_dir.glob("*.pdf")), [])

        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                """
                CREATE TRIGGER reject_test_receipt
                BEFORE INSERT ON receipts
                BEGIN
                    SELECT RAISE(ABORT, 'injected receipt failure');
                END
                """
            )
        metadata_failure = self.create_receipt()
        self.assertEqual(metadata_failure.status_code, 409)
        with self.engine.connect() as connection:
            receipt_count = connection.scalar(
                text("SELECT COUNT(*) FROM receipts")
            )
        self.assertEqual(receipt_count, 0)
        self.assertEqual(list(self.storage_dir.glob("*.pdf")), [])

    def test_receipt_generation_does_not_change_order_or_payments(self):
        with self.engine.connect() as connection:
            before = connection.execute(
                text(
                    """
                    SELECT
                        (SELECT total_amount FROM orders WHERE id = :order_id),
                        (SELECT COUNT(*) FROM payments WHERE order_id = :order_id),
                        (SELECT SUM(amount) FROM payments WHERE order_id = :order_id)
                    """
                ),
                {"order_id": self.order_id},
            ).one()

        response = self.create_receipt()
        self.assertEqual(response.status_code, 201, response.text)

        with self.engine.connect() as connection:
            after = connection.execute(
                text(
                    """
                    SELECT
                        (SELECT total_amount FROM orders WHERE id = :order_id),
                        (SELECT COUNT(*) FROM payments WHERE order_id = :order_id),
                        (SELECT SUM(amount) FROM payments WHERE order_id = :order_id)
                    """
                ),
                {"order_id": self.order_id},
            ).one()
        self.assertEqual(after, before)


if __name__ == "__main__":
    unittest.main()
