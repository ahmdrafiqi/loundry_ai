"""Management through chat: reports, promos, services, and bot resilience."""

import unittest
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import text

from app.cli.telegram_user import main as telegram_user_cli
from app.config.settings import settings
from app.models import Customer, Expense, Order, Promotion, Service
from app.schemas.telegram_intent import IntentEntities, OrderLineIntentEntity
from app.services.telegram_lookup import resolve_period
from app.services.telegram_mutations import MUTATING_INTENTS
from app.telegram_bot.commands import INTENT_COMMANDS
from app.telegram_bot.handler import TelegramUpdateHandler
from app.telegram_bot.state import UpdateDeduplicator
import test_telegram_bot as bot_tests
from test_telegram_bot import FakeIntentClient, FakeTelegramClient, intent


class TelegramManagementTests(unittest.IsolatedAsyncioTestCase):
    # Reuse the fixture without inheriting (and re-running) its test methods.
    setUp = bot_tests.TelegramBotTests.setUp
    tearDown = bot_tests.TelegramBotTests.tearDown
    make_assistant = bot_tests.TelegramBotTests.make_assistant
    deliver = bot_tests.TelegramBotTests.deliver
    count_rows = bot_tests.TelegramBotTests.count_rows

    async def ask(self, name, message="permintaan", **entities):
        assistant = self.make_assistant(
            FakeIntentClient(intent(name, IntentEntities(**entities)))
        )
        return (await self.deliver(assistant, 111111, message)).text

    async def confirm(self, name, **entities):
        preview = await self.ask(name, **entities)
        self.assertIn("Konfirmasi", preview)
        result = await self.deliver(
            self.make_assistant(FakeIntentClient()), 111111, "Ya"
        )
        return preview, result.text

    def run_sql(self, *statements):
        with self.engine.begin() as connection:
            for statement in statements:
                connection.execute(text(statement))

    def order(self):
        with self.session_factory() as db:
            return db.get(Order, 1)

    async def test_commands_work_without_ai(self):
        assistant = self.make_assistant(FakeIntentClient())
        for command, expected in (
            ("/start", "/laporan"),
            ("/bantuan@LaundryBot", "/laporan"),
            ("/layanan", "Cuci Kering"),
            ("/pesanan", "ORD-TEST-001"),
            ("/promo", "TES20"),
            ("/laporan", "Laba"),
            ("/batal", "Tidak ada tindakan"),
        ):
            with self.subTest(command=command):
                reply = await self.deliver(assistant, 111111, command)
                self.assertIn(expected, reply.text)
        self.assertFalse(
            {item.intent for item in INTENT_COMMANDS.values()} & MUTATING_INTENTS
        )

    async def test_cancel_command_drops_a_pending_action(self):
        await self.ask("create_customer", customer_name="Rani")
        assistant = self.make_assistant(FakeIntentClient())
        cancelled = await self.deliver(assistant, 111111, "/batal")
        self.assertIn("dibatalkan", cancelled.text)
        await self.deliver(assistant, 111111, "Ya")
        self.assertEqual(self.count_rows("customers"), 1)

    async def test_customer_and_service_can_be_managed(self):
        _, renamed = await self.confirm(
            "update_customer", customer_name="budi", phone="0899"
        )
        self.assertIn("berhasil diubah", renamed)
        _, created = await self.confirm(
            "create_service",
            service_name="Cuci Karpet",
            price=Decimal("15000"),
            unit="meter",
        )
        self.assertIn("berhasil dibuat", created)
        preview, _ = await self.confirm(
            "update_service", service_name="cuci karpet", price=Decimal("17000")
        )
        self.assertIn("Rp 15.000,00 -> Rp 17.000,00", preview)
        await self.confirm(
            "update_service", service_name="Cuci Karpet", is_active=False
        )
        with self.session_factory() as db:
            self.assertEqual(db.get(Customer, 1).phone, "0899")
            service = db.get(Service, 2)
            self.assertEqual(service.price, Decimal("17000"))
            self.assertFalse(service.is_active)

        _, refused = await self.confirm("delete_customer", customer_name="Budi")
        self.assertIn("riwayat pesanan", refused)
        self.assertEqual(self.count_rows("customers"), 1)

    async def test_exact_customer_is_found_among_many_similar_names(self):
        self.run_sql(
            *(
                f"INSERT INTO customers (name) VALUES ('Budiman {index}')"
                for index in range(15)
            )
        )
        self.assertIn("ID 1: Budi;", await self.ask("get_customer", customer_name="Budi"))
        self.assertIn(
            "Yang mirip: Budiman",
            await self.ask("get_customer", customer_name="Budim"),
        )

    async def test_order_is_resolved_by_customer_or_numeric_id(self):
        for reference in ({"customer_name": "Budi"}, {"order_code": "1"}):
            with self.subTest(reference=reference):
                self.assertIn(
                    "Rp 25.000,00", await self.ask("get_order_balance", **reference)
                )
        self.run_sql(
            "INSERT INTO orders (order_code, customer_id, admin_id, status) "
            "VALUES ('ORD-TEST-0010', 1, 1, 'Diproses')"
        )
        self.assertIn(
            "beberapa pesanan",
            await self.ask("get_order_balance", customer_name="Budi"),
        )
        listed = await self.ask("search_order", status="Diproses")
        self.assertIn("ORD-TEST-0010", listed)
        self.assertNotIn("ORD-TEST-001,", listed)

    async def test_order_preview_shows_total_and_promo_hint(self):
        preview, result = await self.confirm(
            "create_order",
            customer_name="Budi",
            items=[
                OrderLineIntentEntity(
                    service_name="cuci kering", quantity=Decimal("2.5")
                )
            ],
            promo_code="TES20",
        )
        self.assertIn("Total: Rp 25.000,00", preview)
        self.assertIn("belum dihitung", preview)
        self.assertIn("berhasil dibuat", result)
        with self.session_factory() as db:
            self.assertIsNotNone(db.get(Order, 2).estimated_completion)

    async def test_status_rules_protect_payments(self):
        self.assertIn(
            "belum lunas",
            await self.ask("update_order_status", order_id=1, status="Selesai"),
        )
        self.assertIn(
            "Batalkan pembayarannya",
            await self.ask("update_order_status", order_id=1, status="Dibatalkan"),
        )
        _, cancelled = await self.confirm("cancel_payment", customer_name="Budi")
        self.assertIn("berhasil dibatalkan", cancelled)
        _, paid = await self.confirm(
            "create_payment", order_id=1, amount=Decimal("30000")
        )
        self.assertIn("lunas", paid)
        await self.confirm("update_order_status", order_id=1, status="Selesai")
        self.assertEqual(self.order().status, "Selesai")
        self.assertIn(
            "tidak dapat diubah",
            await self.ask("update_order_status", order_id=1, status="Menunggu"),
        )
        self.assertIn(
            "tidak dapat diubah", await self.ask("cancel_payment", payment_id=2)
        )

    async def test_promotion_lifecycle_changes_the_order_total_once(self):
        preview, _ = await self.confirm(
            "create_promotion",
            promo_code="hemat10",
            discount_value=Decimal("10"),
            start_date=datetime(2026, 11, 1),
            end_date=datetime(2026, 12, 31),
            usage_limit=1,
        )
        self.assertIn("Diskon: 10%", preview)
        self.assertIn("31-12-2026", preview)
        with self.session_factory() as db:
            promotion = db.get(Promotion, 2)
            self.assertEqual(promotion.admin_id, 1)
            self.assertEqual(promotion.end_date, datetime(2026, 12, 31, 23, 59, 59))

        _, applied = await self.confirm(
            "apply_promotion", promo_code="HEMAT10", order_id=1
        )
        self.assertIn("Rp 27.000,00", applied)
        order = self.order()
        self.assertEqual(order.discount_amount, Decimal("3000"))
        self.assertEqual(order.total_amount, Decimal("27000"))
        self.assertEqual(self.count_rows("promo_redemptions"), 1)
        self.assertIn(
            "sudah memakai promosi",
            await self.ask("apply_promotion", promo_code="TES20", order_id=1),
        )

        self.run_sql(
            "INSERT INTO orders (order_code, customer_id, admin_id, subtotal, "
            "total_amount, order_date) "
            "VALUES ('ORD-2', 1, 1, 10000, 10000, '2026-12-01 10:00:00')"
        )
        self.assertIn(
            "Kuota promosi sudah habis",
            await self.ask("apply_promotion", promo_code="HEMAT10", order_id=2),
        )
        await self.confirm(
            "update_promotion", promo_code="TES20", is_active=False
        )
        self.assertIn(
            "tidak aktif",
            await self.ask("apply_promotion", promo_code="TES20", order_id=2),
        )

    async def test_promotion_is_refused_when_payments_exceed_new_total(self):
        self.run_sql("UPDATE payments SET amount = 29000")
        _, result = await self.confirm(
            "apply_promotion", promo_code="TES20", order_id=1
        )
        self.assertIn("melebihi total setelah diskon", result)
        self.assertEqual(self.order().total_amount, Decimal("30000"))
        self.assertEqual(self.count_rows("promo_redemptions"), 0)

    async def test_expense_for_yesterday_and_deletion(self):
        await self.confirm(
            "create_expense",
            category_name="operasional",
            description="Bayar listrik",
            amount=Decimal("100000"),
            period="yesterday",
        )
        with self.session_factory() as db:
            self.assertEqual(
                db.get(Expense, 1).expense_date.date(),
                date.today() - timedelta(days=1),
            )
        self.assertIn(
            "Bayar listrik", await self.ask("get_expenses", period="yesterday")
        )
        await self.confirm("delete_expense", expense_id=1)
        self.assertEqual(self.count_rows("expenses"), 0)

        await self.confirm("create_expense_category", category_name="Sewa")
        self.assertIn(
            "Kategori tersedia",
            await self.ask(
                "create_expense",
                category_name="Entah",
                description="x",
                amount=Decimal("1"),
            ),
        )

    async def test_reports_use_the_requested_period(self):
        self.run_sql(
            "UPDATE payments SET payment_date = '2026-12-05 23:30:00'",
            "INSERT INTO payments (order_id, amount, payment_status, payment_date) "
            "VALUES (1, 9999, 'GAGAL', '2026-12-05 10:00:00')",
            "INSERT INTO expenses (category_id, admin_id, expense_code, "
            "description, amount, expense_date) "
            "VALUES (1, 1, 'E1', 'Listrik', 2000, '2026-12-05 08:00:00')",
        )
        report = await self.ask(
            "get_profit_summary",
            date_from=datetime(2026, 12, 1),
            date_to=datetime(2026, 12, 5),
        )
        self.assertIn("Pemasukan: Rp 5.000,00", report)
        self.assertIn("Laba: Rp 3.000,00", report)
        self.assertIn("Piutang saat ini: Rp 25.000,00 dari 1 pesanan", report)
        outside = await self.ask(
            "get_income_summary",
            date_from=datetime(2026, 12, 6),
            date_to=datetime(2026, 12, 7),
        )
        self.assertIn("Pembayaran diterima: Rp 0,00", outside)
        self.assertIn(
            "- Operasional: Rp 2.000,00",
            await self.ask(
                "get_expense_summary",
                date_from=datetime(2026, 12, 5),
                date_to=datetime(2026, 12, 5),
            ),
        )

    def test_relative_periods(self):
        today = date(2026, 3, 4)  # Wednesday
        for period, expected in {
            "today": (today, today),
            "yesterday": (date(2026, 3, 3), date(2026, 3, 3)),
            "this_week": (date(2026, 3, 2), today),
            "last_week": (date(2026, 2, 23), date(2026, 3, 1)),
            "this_month": (date(2026, 3, 1), today),
            "last_month": (date(2026, 2, 1), date(2026, 2, 28)),
            "this_year": (date(2026, 1, 1), today),
        }.items():
            with self.subTest(period=period):
                self.assertEqual(
                    resolve_period(IntentEntities(period=period), today=today),
                    expected,
                )

    async def test_receipt_is_refreshed_and_similar_codes_do_not_conflict(self):
        self.run_sql(
            "INSERT INTO orders (order_code, customer_id, admin_id) "
            "VALUES ('ORD-TEST-0010', 1, 1)",
            "INSERT INTO receipts (order_id, receipt_number, pdf_path) "
            "VALUES (2, 'R2', 'R2.pdf')",
        )
        await self.confirm("generate_receipt", order_code="ORD-TEST-001")
        storage = Path(settings.receipt_storage_dir)
        first_file = next(storage.iterdir()).name

        preview, result = await self.confirm("generate_receipt", order_id=1)
        self.assertIn("diperbarui", preview)
        self.assertIn("berhasil diperbarui", result)
        files = [path.name for path in storage.iterdir()]
        self.assertEqual(len(files), 1)
        self.assertNotEqual(files[0], first_file)
        self.assertEqual(self.count_rows("receipts"), 2)

    async def test_unexpected_failure_is_reported_and_bot_keeps_running(self):
        telegram = FakeTelegramClient()
        handler = TelegramUpdateHandler(
            session_factory=self.session_factory,
            assistant=self.make_assistant(
                FakeIntentClient(
                    RuntimeError("unexpected"),
                    intent("list_services"),
                )
            ),
            client=telegram,
            deduplicator=UpdateDeduplicator(10),
        )

        def update(update_id):
            return {
                "update_id": update_id,
                "message": {
                    "chat": {"id": 111111, "type": "private"},
                    "from": {"id": 111111},
                    "text": "daftar layanan",
                },
            }

        with self.assertLogs("laundry.telegram_bot", level="ERROR"):
            self.assertTrue(await handler.handle_update(update(1)))
        self.assertTrue(await handler.handle_update(update(2)))
        self.assertIn("gangguan sistem", telegram.messages[0][1])
        self.assertIn("Cuci Kering", telegram.messages[1][1])

    async def test_invalid_values_get_a_readable_message(self):
        message = await self.ask(
            "create_order",
            customer_name="Budi",
            items=[
                OrderLineIntentEntity(
                    service_name="Cuci Kering", quantity=Decimal("1.234")
                )
            ],
        )
        self.assertIn("kuantitas", message)
        self.assertNotIn("pydantic", message)

    def test_cli_registers_and_revokes_access(self):
        def run(*arguments):
            with patch("builtins.print"):
                return telegram_user_cli(
                    list(arguments), session_factory=self.session_factory
                )

        self.assertEqual(run("add", "333", "Kasir"), 0)
        self.assertEqual(run("list"), 0)
        self.assertEqual(run("deactivate", "333"), 0)
        self.assertEqual(run("deactivate", "333"), 1)
        self.assertEqual(run("add", "333", "Kasir Baru"), 0)
        with self.engine.connect() as connection:
            row = connection.execute(
                text(
                    "SELECT full_name, is_active FROM telegram_users "
                    "WHERE telegram_id = 333"
                )
            ).one()
        self.assertEqual(tuple(row), ("Kasir Baru", 1))


if __name__ == "__main__":
    unittest.main()
