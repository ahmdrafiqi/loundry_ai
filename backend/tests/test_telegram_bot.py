import tempfile
import unittest
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.config.settings import settings
from app.models import ChatLog, Expense, Order, Payment
from app.schemas.telegram_intent import (
    IntentEntities,
    OrderLineIntentEntity,
    TelegramIntentResult,
)
from app.telegram_bot.assistant import TelegramAssistant, redact_sensitive_text
from app.telegram_bot.handler import TelegramUpdateHandler
from app.telegram_bot.state import ConversationState, UpdateDeduplicator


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
    CREATE TABLE telegram_users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        telegram_id BIGINT NOT NULL UNIQUE,
        username VARCHAR(100),
        full_name VARCHAR(150) NOT NULL,
        is_active BOOLEAN NOT NULL DEFAULT 1,
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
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
        telegram_user_id INTEGER REFERENCES telegram_users(id) ON DELETE RESTRICT,
        order_date DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        estimated_completion DATETIME,
        subtotal NUMERIC(12, 2) NOT NULL DEFAULT 0,
        discount_amount NUMERIC(12, 2) NOT NULL DEFAULT 0,
        total_amount NUMERIC(12, 2) NOT NULL DEFAULT 0,
        status VARCHAR(30) NOT NULL DEFAULT 'Menunggu',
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
    CREATE TABLE payments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE RESTRICT,
        amount NUMERIC(12, 2) NOT NULL CHECK (amount > 0),
        payment_method VARCHAR(30) NOT NULL DEFAULT 'CASH',
        payment_status VARCHAR(20) NOT NULL DEFAULT 'BERHASIL',
        payment_date DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        notes TEXT,
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        CHECK (payment_status IN ('BERHASIL','MENUNGGU','GAGAL','DIBATALKAN'))
    )
    """,
    """
    CREATE TABLE expense_categories (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        category_name VARCHAR(100) NOT NULL UNIQUE,
        description TEXT
    )
    """,
    """
    CREATE TABLE expenses (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        category_id INTEGER NOT NULL
            REFERENCES expense_categories(id) ON DELETE RESTRICT,
        admin_id INTEGER REFERENCES admins(id) ON DELETE RESTRICT,
        telegram_user_id INTEGER
            REFERENCES telegram_users(id) ON DELETE RESTRICT,
        expense_code VARCHAR(30) NOT NULL UNIQUE,
        description TEXT NOT NULL,
        amount NUMERIC(12, 2) NOT NULL CHECK (amount > 0),
        expense_date DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        notes TEXT,
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        CHECK (
            (admin_id IS NOT NULL AND telegram_user_id IS NULL) OR
            (admin_id IS NULL AND telegram_user_id IS NOT NULL)
        )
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
    CREATE TABLE promotion_services (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        promotion_id INTEGER NOT NULL REFERENCES promotions(id),
        service_id INTEGER NOT NULL REFERENCES services(id),
        UNIQUE (promotion_id, service_id)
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
    """
    CREATE TABLE chat_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        telegram_user_id INTEGER NOT NULL
            REFERENCES telegram_users(id) ON DELETE RESTRICT,
        message TEXT NOT NULL,
        detected_intent VARCHAR(100),
        ai_response TEXT,
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """,
)


class FakeIntentClient:
    def __init__(self, *results):
        self.results = list(results)
        self.messages = []

    async def classify(self, message):
        self.messages.append(message)
        if not self.results:
            raise AssertionError("Unexpected AI classification request")
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


class FakeTelegramClient:
    def __init__(self):
        self.messages = []
        self.documents = []

    async def send_message(self, chat_id, message):
        self.messages.append((chat_id, message))

    async def send_document(self, chat_id, path, *, caption=None):
        self.documents.append((chat_id, Path(path), caption))


def intent(name, entities=None, *, requires_confirmation=True):
    return TelegramIntentResult(
        intent=name,
        entities=entities or IntentEntities(),
        requires_confirmation=requires_confirmation,
    )


class TelegramBotTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.previous_receipt_dir = settings.receipt_storage_dir
        settings.receipt_storage_dir = Path(self.temporary_directory.name) / "receipts"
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
                VALUES ('Admin', 'admin@example.invalid', 'test-hash')
                """
            )
            connection.exec_driver_sql(
                """
                INSERT INTO telegram_users (telegram_id, full_name, is_active)
                VALUES (111111, 'Telegram Admin', 1), (222222, 'Other Admin', 1)
                """
            )
            connection.exec_driver_sql(
                "INSERT INTO customers (name, phone) VALUES ('Budi', '08123456789')"
            )
            connection.exec_driver_sql(
                """
                INSERT INTO services (service_name, price, unit, is_active)
                VALUES ('Cuci Kering', 10000, 'kg', 1)
                """
            )
            connection.exec_driver_sql(
                """
                INSERT INTO expense_categories (category_name)
                VALUES ('Operasional')
                """
            )
            connection.exec_driver_sql(
                """
                INSERT INTO orders (
                    order_code, customer_id, admin_id, subtotal, total_amount,
                    status, order_date
                )
                VALUES (
                    'ORD-TEST-001', 1, 1, 30000, 30000, 'Menunggu',
                    '2026-12-01 09:00:00'
                )
                """
            )
            connection.exec_driver_sql(
                """
                INSERT INTO order_details (
                    order_id, service_id, quantity, unit_price, subtotal
                )
                VALUES (1, 1, 3, 10000, 30000)
                """
            )
            connection.exec_driver_sql(
                """
                INSERT INTO payments (
                    order_id, amount, payment_method, payment_status
                )
                VALUES (1, 5000, 'CASH', 'BERHASIL')
                """
            )
            connection.exec_driver_sql(
                """
                INSERT INTO promotions (
                    admin_id, promo_name, promo_code, discount_type, discount_value,
                    start_date, end_date, is_active
                )
                VALUES (
                    1, 'Promo Tes', 'TES20', 'PERCENTAGE', 20,
                    '2026-01-01 00:00:00', '2027-01-01 00:00:00', 1
                )
                """
            )

        self.session_factory = sessionmaker(
            bind=self.engine,
            autoflush=False,
            expire_on_commit=False,
        )
        self.clock_value = 100.0
        self.state = ConversationState()

    def tearDown(self):
        self.engine.dispose()
        settings.receipt_storage_dir = self.previous_receipt_dir
        self.temporary_directory.cleanup()

    def make_assistant(self, fake_ai, *, ttl=120):
        return TelegramAssistant(
            fake_ai,
            state=self.state,
            clock=lambda: self.clock_value,
            confirmation_ttl_seconds=ttl,
        )

    async def deliver(
        self,
        assistant,
        telegram_id,
        message,
        *,
        chat_type="private",
        update_id=None,
    ):
        with self.session_factory() as db:
            return await assistant.handle_message(
                db,
                telegram_id=telegram_id,
                update_id=update_id,
                text=message,
                chat_type=chat_type,
            )

    def count_rows(self, table_name):
        with self.engine.connect() as connection:
            return connection.scalar(text(f"SELECT COUNT(*) FROM {table_name}"))

    async def test_allowlist_is_checked_before_ai_and_chat_logging(self):
        fake_ai = FakeIntentClient(intent("search_customer", IntentEntities(query="Budi")))
        assistant = self.make_assistant(fake_ai)

        denied = await self.deliver(assistant, 999999, "cari pelanggan Budi")
        self.assertEqual(denied.text, "Akses tidak diizinkan.")
        self.assertEqual(fake_ai.messages, [])
        self.assertEqual(self.count_rows("chat_logs"), 0)

        allowed = await self.deliver(assistant, 111111, "cari pelanggan Budi")
        self.assertIn("Budi", allowed.text)
        with self.session_factory() as db:
            log = db.query(ChatLog).one()
            self.assertEqual(log.telegram_user_id, 1)
            self.assertEqual(log.detected_intent, "search_customer")

    async def test_empty_group_and_oversized_messages_never_reach_ai(self):
        fake_ai = FakeIntentClient()
        assistant = self.make_assistant(fake_ai)

        empty = await self.deliver(assistant, 111111, "  ")
        group = await self.deliver(
            assistant,
            111111,
            "cari pelanggan",
            chat_type="group",
        )
        oversized = await self.deliver(assistant, 111111, "x" * 4001)

        self.assertIn("kosong", empty.text.lower())
        self.assertIn("pribadi", group.text.lower())
        self.assertIn("terlalu panjang", oversized.text.lower())
        self.assertEqual(fake_ai.messages, [])

    async def test_order_clarification_preview_and_confirmation_are_user_bound(self):
        fake_ai = FakeIntentClient(
            intent(
                "create_order",
                IntentEntities(
                    customer_name="Budi",
                    items=[
                        OrderLineIntentEntity(service_name="Cuci Kering")
                    ],
                ),
            ),
            intent(
                "create_order",
                IntentEntities(
                    customer_name="Budi",
                    items=[
                        OrderLineIntentEntity(
                            service_name="Cuci Kering",
                            quantity=Decimal("3"),
                        )
                    ],
                ),
            ),
        )
        assistant = self.make_assistant(fake_ai)

        clarification = await self.deliver(
            assistant,
            111111,
            "buat pesanan untuk Budi, cuci kering",
        )
        self.assertIn("kuantitas", clarification.text)
        self.assertEqual(self.count_rows("orders"), 1)

        preview = await self.deliver(assistant, 111111, "3 kg")
        self.assertIn("Konfirmasi", preview.text)
        self.assertIn("Cuci Kering", preview.text)
        self.assertEqual(self.count_rows("orders"), 1)
        self.assertIn("3 kg", fake_ai.messages[-1])

        other_user = await self.deliver(assistant, 222222, "Ya")
        self.assertIn("Tidak ada tindakan", other_user.text)
        self.assertEqual(self.count_rows("orders"), 1)

        confirmed = await self.deliver(assistant, 111111, "Ya")
        self.assertIn("berhasil dibuat", confirmed.text)
        self.assertEqual(self.count_rows("orders"), 2)
        with self.engine.connect() as connection:
            row = connection.execute(
                text(
                    "SELECT admin_id, telegram_user_id FROM orders "
                    "WHERE order_code LIKE 'ORD-TG-%'"
                )
            ).one()
        self.assertIsNone(row.admin_id)
        self.assertEqual(row.telegram_user_id, 1)

        duplicate_confirmation = await self.deliver(assistant, 111111, "Ya")
        self.assertIn("Tidak ada tindakan", duplicate_confirmation.text)
        self.assertEqual(self.count_rows("orders"), 2)

    async def test_confirmation_is_mandatory_even_if_ai_says_otherwise(self):
        fake_ai = FakeIntentClient(
            intent(
                "create_customer",
                IntentEntities(customer_name="Ayu"),
                requires_confirmation=False,
            )
        )
        assistant = self.make_assistant(fake_ai)
        preview = await self.deliver(assistant, 111111, "buat pelanggan Ayu")

        self.assertIn("Konfirmasi", preview.text)
        self.assertEqual(self.count_rows("customers"), 1)
        created = await self.deliver(assistant, 111111, "setuju")
        self.assertIn("berhasil dibuat", created.text)
        self.assertEqual(self.count_rows("customers"), 2)

    async def test_confirmation_must_use_a_later_telegram_update(self):
        fake_ai = FakeIntentClient(
            intent("create_customer", IntentEntities(customer_name="Rani"))
        )
        assistant = self.make_assistant(fake_ai)
        preview = await self.deliver(
            assistant, 111111, "buat pelanggan Rani", update_id=20
        )
        self.assertIn("Konfirmasi", preview.text)

        replayed = await self.deliver(
            assistant, 111111, "Ya", update_id=20
        )
        self.assertIn("tidak valid", replayed.text.lower())
        self.assertEqual(self.count_rows("customers"), 1)

        confirmed = await self.deliver(
            assistant, 111111, "Ya", update_id=21
        )
        self.assertIn("berhasil dibuat", confirmed.text)
        self.assertEqual(self.count_rows("customers"), 2)

    async def test_expired_confirmation_and_yes_without_pending_do_nothing(self):
        fake_ai = FakeIntentClient(
            intent("create_customer", IntentEntities(customer_name="Rani"))
        )
        assistant = self.make_assistant(fake_ai, ttl=10)
        await self.deliver(assistant, 111111, "buat pelanggan Rani")
        self.clock_value += 11

        expired = await self.deliver(assistant, 111111, "Ya")
        self.assertIn("kedaluwarsa", expired.text.lower())
        self.assertEqual(self.count_rows("customers"), 1)
        bare_yes = await self.deliver(assistant, 111111, "Ya")
        self.assertIn("Tidak ada tindakan", bare_yes.text)
        self.assertEqual(self.count_rows("customers"), 1)

    async def test_confirmation_revalidates_business_data_before_mutation(self):
        fake_ai = FakeIntentClient(
            intent(
                "create_order",
                IntentEntities(
                    customer_name="Budi",
                    items=[
                        OrderLineIntentEntity(
                            service_name="Cuci Kering",
                            quantity=Decimal("2"),
                        )
                    ],
                ),
            )
        )
        assistant = self.make_assistant(fake_ai)
        preview = await self.deliver(assistant, 111111, "buat pesanan Budi")
        self.assertIn("Konfirmasi", preview.text)
        with self.engine.begin() as connection:
            connection.execute(
                text("UPDATE services SET is_active = 0 WHERE id = 1")
            )

        rejected = await self.deliver(assistant, 111111, "Ya")
        self.assertIn("tidak aktif", rejected.text)
        self.assertEqual(self.count_rows("orders"), 1)

    async def test_changed_price_requires_a_fresh_confirmation(self):
        fake_ai = FakeIntentClient(
            intent(
                "create_order",
                IntentEntities(
                    customer_name="Budi",
                    items=[
                        OrderLineIntentEntity(
                            service_name="Cuci Kering",
                            quantity=Decimal("2"),
                        )
                    ],
                ),
            )
        )
        assistant = self.make_assistant(fake_ai)
        await self.deliver(assistant, 111111, "buat pesanan Budi")
        with self.engine.begin() as connection:
            connection.execute(text("UPDATE services SET price = 12000 WHERE id = 1"))

        changed = await self.deliver(assistant, 111111, "Ya")
        self.assertIn("Data berubah", changed.text)
        self.assertIn("Rp 12.000,00", changed.text)
        self.assertEqual(self.count_rows("orders"), 1)

        confirmed = await self.deliver(assistant, 111111, "Ya")
        self.assertIn("berhasil dibuat", confirmed.text)
        with self.engine.connect() as connection:
            total = connection.scalar(
                text("SELECT total_amount FROM orders WHERE order_code LIKE 'ORD-TG-%'")
            )
        self.assertEqual(Decimal(str(total)), Decimal("24000.00"))

    async def test_payment_and_expense_mutations_wait_for_confirmation(self):
        fake_ai = FakeIntentClient(
            intent(
                "create_payment",
                IntentEntities(
                    order_code="ORD-TEST-001",
                    amount=Decimal("1000"),
                    payment_method="TRANSFER",
                ),
            ),
            intent(
                "create_expense",
                IntentEntities(
                    category_name="Operasional",
                    description="Beli deterjen",
                    amount=Decimal("25000"),
                ),
            ),
        )
        assistant = self.make_assistant(fake_ai)

        payment_preview = await self.deliver(
            assistant,
            111111,
            "catat pembayaran 1000 untuk ORD-TEST-001",
        )
        self.assertIn("Konfirmasi", payment_preview.text)
        self.assertEqual(self.count_rows("payments"), 1)
        payment_result = await self.deliver(assistant, 111111, "Ya")
        self.assertIn("berhasil dicatat", payment_result.text)
        self.assertEqual(self.count_rows("payments"), 2)

        expense_preview = await self.deliver(
            assistant,
            111111,
            "catat pengeluaran deterjen 25000 operasional",
        )
        self.assertIn("Konfirmasi", expense_preview.text)
        self.assertEqual(self.count_rows("expenses"), 0)
        expense_result = await self.deliver(assistant, 111111, "Ya")
        self.assertIn("berhasil dicatat", expense_result.text)
        with self.session_factory() as db:
            expense = db.query(Expense).one()
            self.assertIsNone(expense.admin_id)
            self.assertEqual(expense.telegram_user_id, 1)

    async def test_promotion_validation_is_read_only_and_reports_are_unsupported(self):
        fake_ai = FakeIntentClient(
            intent(
                "validate_promotion",
                IntentEntities(promo_code="TES20", order_id=1),
            ),
            intent("get_profit_summary"),
        )
        assistant = self.make_assistant(fake_ai)
        before_total = Decimal("30000")

        result = await self.deliver(assistant, 111111, "validasi TES20 untuk order 1")
        self.assertIn("valid", result.text.lower())
        self.assertEqual(self.count_rows("promo_redemptions"), 0)
        with self.engine.connect() as connection:
            self.assertEqual(
                Decimal(
                    str(
                        connection.scalar(
                            text("SELECT total_amount FROM orders WHERE id = 1")
                        )
                    )
                ),
                before_total,
            )

        report = await self.deliver(assistant, 111111, "berapa profit bulan ini")
        self.assertIn("belum didukung", report.text)

    async def test_receipt_confirmation_sends_pdf_through_telegram_adapter(self):
        fake_ai = FakeIntentClient(
            intent("generate_receipt", IntentEntities(order_id=1))
        )
        assistant = self.make_assistant(fake_ai)
        fake_telegram = FakeTelegramClient()
        handler = TelegramUpdateHandler(
            session_factory=self.session_factory,
            assistant=assistant,
            client=fake_telegram,
            deduplicator=UpdateDeduplicator(100),
        )

        await handler.handle_update(
            {
                "update_id": 101,
                "message": {
                    "chat": {"id": 111111, "type": "private"},
                    "from": {"id": 111111},
                    "text": "buat receipt untuk order 1",
                },
            }
        )
        self.assertEqual(self.count_rows("receipts"), 0)
        await handler.handle_update(
            {
                "update_id": 102,
                "message": {
                    "chat": {"id": 111111, "type": "private"},
                    "from": {"id": 111111},
                    "text": "Ya",
                },
            }
        )

        self.assertEqual(self.count_rows("receipts"), 1)
        self.assertEqual(len(fake_telegram.documents), 1)
        self.assertTrue(fake_telegram.documents[0][1].read_bytes().startswith(b"%PDF-"))

    async def test_duplicate_updates_and_sensitive_text_are_handled(self):
        fake_ai = FakeIntentClient(
            intent("search_customer", IntentEntities(query="Budi"))
        )
        assistant = self.make_assistant(fake_ai)
        fake_telegram = FakeTelegramClient()
        handler = TelegramUpdateHandler(
            session_factory=self.session_factory,
            assistant=assistant,
            client=fake_telegram,
            deduplicator=UpdateDeduplicator(100),
        )
        update = {
            "update_id": 201,
            "message": {
                "chat": {"id": 111111, "type": "private"},
                "from": {"id": 111111},
                "text": "cari Budi password=do-not-log",
            },
        }

        first = await handler.handle_update(update)
        duplicate = await handler.handle_update(update)

        self.assertTrue(first)
        self.assertFalse(duplicate)
        self.assertEqual(len(fake_ai.messages), 1)
        self.assertNotIn("do-not-log", fake_ai.messages[0])
        self.assertEqual(len(fake_telegram.messages), 1)
        with self.session_factory() as db:
            log = db.query(ChatLog).one()
            self.assertNotIn("do-not-log", log.message)
            self.assertEqual(log.detected_intent, "search_customer")

        self.assertEqual(
            redact_sensitive_text("Bearer abc.def; 123456:abcdefghijklmnopqrstu"),
            "[REDACTED]; [REDACTED]",
        )


if __name__ == "__main__":
    unittest.main()
