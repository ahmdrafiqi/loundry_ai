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
    CREATE TABLE expense_categories (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        category_name VARCHAR(100) COLLATE utf8mb4_unicode_ci NOT NULL UNIQUE,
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
)


class ExpenseApiTests(unittest.TestCase):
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
                CREATE TRIGGER reject_test_expense
                BEFORE INSERT ON expenses
                WHEN NEW.expense_code = 'EXP-FAIL'
                BEGIN
                    SELECT RAISE(ABORT, 'injected expense failure');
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
                name="Expense Test Admin",
                email="expense-test@example.invalid",
                password="test-only-hash",
                is_active=True,
            )
            db.add(admin)
            db.commit()
            self.admin_id = admin.id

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

    def create_category(self, name="Operasional", description="Biaya rutin"):
        return self.client.post(
            "/api/v1/expense-categories",
            headers=self.headers,
            json={"category_name": name, "description": description},
        )

    def create_expense(
        self,
        category_id,
        *,
        code="EXP-001",
        description="Biaya listrik",
        amount="25.00",
        expense_date=None,
        notes="Catatan",
    ):
        body = {
            "category_id": category_id,
            "expense_code": code,
            "description": description,
            "amount": amount,
            "notes": notes,
        }
        if expense_date is not None:
            body["expense_date"] = expense_date
        return self.client.post(
            "/api/v1/expenses",
            headers=self.headers,
            json=body,
        )

    def test_category_crud_search_duplicate_and_delete_guard(self):
        self.assertEqual(
            self.client.get("/api/v1/expense-categories").status_code,
            401,
        )
        first = self.create_category()
        second = self.create_category("Transportasi", None)
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 201)
        self.assertEqual(
            self.create_category().status_code,
            409,
        )

        categories_page = self.client.get(
            "/api/v1/expense-categories?page=1&page_size=1",
            headers=self.headers,
        )
        self.assertEqual(categories_page.status_code, 200)
        self.assertEqual(categories_page.json()["total"], 2)
        self.assertEqual(len(categories_page.json()["items"]), 1)

        categories = self.client.get(
            "/api/v1/expense-categories?search=trans",
            headers=self.headers,
        )
        self.assertEqual(categories.status_code, 200)
        self.assertEqual(categories.json()["total"], 1)
        self.assertEqual(categories.json()["items"][0]["category_name"], "Transportasi")
        category_detail = self.client.get(
            f"/api/v1/expense-categories/{first.json()['id']}",
            headers=self.headers,
        )
        self.assertEqual(category_detail.status_code, 200)

        patched = self.client.patch(
            f"/api/v1/expense-categories/{first.json()['id']}",
            headers=self.headers,
            json={"description": "Biaya bulanan"},
        )
        self.assertEqual(patched.status_code, 200)
        self.assertEqual(patched.json()["category_name"], "Operasional")
        self.assertEqual(patched.json()["description"], "Biaya bulanan")

        expense = self.create_expense(first.json()["id"])
        self.assertEqual(expense.status_code, 201)
        in_use = self.client.delete(
            f"/api/v1/expense-categories/{first.json()['id']}",
            headers=self.headers,
        )
        self.assertEqual(in_use.status_code, 409)

        removable = self.client.delete(
            f"/api/v1/expense-categories/{second.json()['id']}",
            headers=self.headers,
        )
        self.assertEqual(removable.status_code, 204)

    def test_expense_create_list_filters_detail_and_database_defaults(self):
        category = self.create_category()
        other_category = self.create_category("Utilitas")
        category_id = category.json()["id"]
        other_category_id = other_category.json()["id"]

        first = self.create_expense(
            category_id,
            code="EXP-101",
            description="Tagihan listrik",
            amount="25.00",
            expense_date="2026-12-03T10:00:00",
        )
        second = self.create_expense(
            category_id,
            code="EXP-102",
            description="Tagihan air",
            amount="75.00",
            expense_date="2026-12-04T10:00:00",
        )
        third = self.create_expense(
            other_category_id,
            code="EXP-103",
            description="Internet kantor",
            amount="50.00",
        )
        self.assertEqual(
            [first.status_code, second.status_code, third.status_code], [201] * 3
        )
        self.assertEqual(first.json()["admin_id"], self.admin_id)
        self.assertIsNone(first.json()["telegram_user_id"])
        self.assertEqual(first.json()["category"]["category_name"], "Operasional")
        self.assertIsNotNone(third.json()["expense_date"])

        page = self.client.get(
            "/api/v1/expenses?page=1&page_size=1",
            headers=self.headers,
        )
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.json()["total"], 3)
        self.assertEqual(len(page.json()["items"]), 1)

        filtered = self.client.get(
            f"/api/v1/expenses?category_id={category_id}"
            "&date_from=2026-12-04T00:00:00"
            "&date_to=2026-12-04T23:59:59"
            "&amount_min=50&amount_max=100&search=air",
            headers=self.headers,
        )
        self.assertEqual(filtered.status_code, 200)
        self.assertEqual(filtered.json()["total"], 1)
        self.assertEqual(filtered.json()["items"][0]["expense_code"], "EXP-102")

        detail = self.client.get(
            f"/api/v1/expenses/{second.json()['id']}",
            headers=self.headers,
        )
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["category"]["id"], category_id)
        self.assertEqual(Decimal(detail.json()["amount"]), Decimal("75.00"))

    def test_expense_validation_patch_semantics_and_delete(self):
        category = self.create_category()
        category_id = category.json()["id"]
        self.assertEqual(
            self.create_expense(category_id, code="EXP-ZERO", amount="0").status_code,
            422,
        )
        self.assertEqual(
            self.create_expense(category_id, code="EXP-NEG", amount="-1").status_code,
            422,
        )
        self.assertEqual(
            self.create_expense(99999, code="EXP-NOCAT").status_code,
            404,
        )
        spoofed_admin = self.client.post(
            "/api/v1/expenses",
            headers=self.headers,
            json={
                "category_id": category_id,
                "expense_code": "EXP-SPOOF",
                "description": "Biaya listrik",
                "amount": "5.00",
                "admin_id": 99999,
            },
        )
        self.assertEqual(spoofed_admin.status_code, 422)

        created = self.create_expense(category_id)
        self.assertEqual(created.status_code, 201)
        expense_id = created.json()["id"]
        updated = self.client.patch(
            f"/api/v1/expenses/{expense_id}",
            headers=self.headers,
            json={"amount": "40.00"},
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(Decimal(updated.json()["amount"]), Decimal("40.00"))
        self.assertEqual(updated.json()["description"], "Biaya listrik")
        self.assertEqual(updated.json()["notes"], "Catatan")

        replacement_category = self.create_category("Pengadaan")
        category_changed = self.client.patch(
            f"/api/v1/expenses/{expense_id}",
            headers=self.headers,
            json={"category_id": replacement_category.json()["id"]},
        )
        self.assertEqual(category_changed.status_code, 200)
        self.assertEqual(
            category_changed.json()["category"]["category_name"],
            "Pengadaan",
        )
        self.assertEqual(category_changed.json()["description"], "Biaya listrik")

        missing_category = self.client.patch(
            f"/api/v1/expenses/{expense_id}",
            headers=self.headers,
            json={"category_id": 99999},
        )
        self.assertEqual(missing_category.status_code, 404)

        deleted = self.client.delete(
            f"/api/v1/expenses/{expense_id}",
            headers=self.headers,
        )
        self.assertEqual(deleted.status_code, 204)
        self.assertEqual(
            self.client.get(
                f"/api/v1/expenses/{expense_id}",
                headers=self.headers,
            ).status_code,
            404,
        )

    def test_duplicate_code_conflict_and_insert_failure_rolls_back(self):
        category = self.create_category()
        category_id = category.json()["id"]
        first = self.create_expense(category_id)
        self.assertEqual(first.status_code, 201)
        self.assertEqual(
            self.create_expense(category_id).status_code,
            409,
        )
        self.assertEqual(
            self.create_expense(category_id, code="EXP-FAIL").status_code,
            409,
        )
        with self.engine.connect() as connection:
            failure_count = connection.scalar(
                text("SELECT COUNT(*) FROM expenses WHERE expense_code = 'EXP-FAIL'")
            )
            total_count = connection.scalar(text("SELECT COUNT(*) FROM expenses"))
        self.assertEqual(failure_count, 0)
        self.assertEqual(total_count, 1)


if __name__ == "__main__":
    unittest.main()
