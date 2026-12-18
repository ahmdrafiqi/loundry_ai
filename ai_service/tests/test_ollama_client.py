import json
import ast
import unittest
from datetime import date
from pathlib import Path

import httpx
from pydantic import ValidationError

from app.ollama_client import (
    OllamaConfigurationError,
    OllamaIntentClient,
    OllamaResponseError,
    OllamaUnavailable,
)
from app.prompt import (
    build_output_schema,
    build_system_prompt,
    clean_entities,
    normalize_amounts,
)
from app.schemas import IntentResult
from app.settings import AISettings


class OllamaClientTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.config = AISettings(
            ollama_base_url="http://127.0.0.1:11434",
            ollama_model="test-model",
            ollama_timeout_seconds=1,
            _env_file=None,
        )

    async def test_parses_structured_intent_and_sends_only_message_to_local_model(self):
        captured = {}
        intent = {
            "intent": "search_customer",
            "entities": {"query": "Budi"},
            "missing_fields": [],
            "requires_confirmation": False,
        }

        def respond(request):
            captured["url"] = str(request.url)
            captured["body"] = json.loads(request.content)
            return httpx.Response(
                200,
                json={"message": {"content": json.dumps(intent)}},
                request=request,
            )

        client = OllamaIntentClient(
            self.config,
            transport=httpx.MockTransport(respond),
        )
        result = await client.classify("Cari pelanggan Budi")

        self.assertEqual(result.intent, "search_customer")
        self.assertEqual(result.entities.query, "Budi")
        self.assertEqual(captured["url"], "http://127.0.0.1:11434/api/chat")
        self.assertEqual(captured["body"]["model"], "test-model")
        self.assertEqual(
            captured["body"]["messages"][-1]["content"],
            "Cari pelanggan Budi",
        )
        system_prompt = captured["body"]["messages"][0]["content"]
        self.assertIn("Do not produce SQL", system_prompt)
        self.assertIn("items must be a JSON array of objects", system_prompt)
        self.assertIn("Keep a multi-word service name", system_prompt)
        self.assertIn(date.today().isoformat(), system_prompt)
        self.assertEqual(captured["body"]["options"]["temperature"], 0)

    async def test_rejects_invalid_json_and_unknown_intents(self):
        for content in (
            "not-json",
            json.dumps(
                {
                    "intent": "execute_sql",
                    "entities": {},
                    "missing_fields": [],
                    "requires_confirmation": False,
                }
            ),
            json.dumps(
                {
                    "intent": "create_order",
                    "entities": {
                        "customer_name": "Budi",
                        "items": "3 kg cuci kering",
                    },
                    "missing_fields": [],
                    "requires_confirmation": True,
                }
            ),
        ):
            with self.subTest(content=content):
                client = OllamaIntentClient(
                    self.config,
                    transport=httpx.MockTransport(
                        lambda request: httpx.Response(
                            200,
                            json={"message": {"content": content}},
                            request=request,
                        )
                    ),
                )
                with self.assertRaises(OllamaResponseError):
                    await client.classify("test")

    async def test_parses_order_items_using_backend_entity_shape(self):
        intent = {
            "intent": "create_order",
            "entities": {
                "customer_name": "Budi",
                "items": [
                    {
                        "service_name": "Cuci Kering",
                        "quantity": 3,
                    }
                ],
            },
            "missing_fields": [],
            "requires_confirmation": True,
        }
        client = OllamaIntentClient(
            self.config,
            transport=httpx.MockTransport(
                lambda request: httpx.Response(
                    200,
                    json={"message": {"content": json.dumps(intent)}},
                    request=request,
                )
            ),
        )

        result = await client.classify("Buat pesanan untuk Budi, 3 kg cuci kering")

        self.assertEqual(result.entities.customer_name, "Budi")
        self.assertEqual(len(result.entities.items), 1)
        self.assertEqual(result.entities.items[0].service_name, "Cuci Kering")
        self.assertEqual(result.entities.items[0].quantity, 3)

    async def test_maps_local_connection_failure_and_missing_model(self):
        def fail(request):
            raise httpx.ConnectError("unavailable", request=request)

        client = OllamaIntentClient(
            self.config,
            transport=httpx.MockTransport(fail),
        )
        with self.assertRaises(OllamaUnavailable):
            await client.classify("test")

        no_model = AISettings(
            ollama_base_url="http://127.0.0.1:11434",
            ollama_model=None,
            _env_file=None,
        )
        with self.assertRaises(OllamaConfigurationError):
            await OllamaIntentClient(no_model).classify("test")

    async def test_ungrounded_ids_are_dropped_from_the_model_answer(self):
        content = json.dumps(
            {
                "intent": "create_payment",
                "entities": {
                    "customer_name": "Budi",
                    "customer_id": 1,
                    "order_code": "ORD-001",
                    "order_id": 12,
                    "amount": 50000,
                    "notes": "",
                    "address": None,
                },
            }
        )
        client = OllamaIntentClient(
            self.config,
            transport=httpx.MockTransport(
                lambda request: httpx.Response(
                    200, json={"message": {"content": content}}
                )
            ),
        )

        result = await client.classify("Budi bayar 50rb untuk pesanan 12")

        self.assertEqual(
            result.entities.model_dump(exclude_none=True),
            {"customer_name": "Budi", "order_id": 12, "amount": 50000},
        )

    def test_normalizes_indonesian_amounts_without_touching_other_numbers(self):
        for source, expected in (
            ("bayar 50rb", "bayar 50000"),
            ("bayar Rp 50.000 tunai", "bayar Rp 50000 tunai"),
            ("beli mesin 1,5 juta", "beli mesin 1500000"),
            ("gaji 2 jt dan 25 ribu", "gaji 2000000 dan 25000"),
            ("listrik Rp1.250.000.", "listrik Rp1250000."),
            ("cuci 3 kg", "cuci 3 kg"),
            ("cuci 3,5 kilo", "cuci 3,5 kilo"),
            ("nomor 08123456789", "nomor 08123456789"),
            ("promo HEMAT-10K", "promo HEMAT-10K"),
            ("pesanan ORD-TG-20261201-12345678", "pesanan ORD-TG-20261201-12345678"),
        ):
            with self.subTest(source=source):
                self.assertEqual(normalize_amounts(source), expected)

    def test_output_schema_only_contains_grammar_friendly_constraints(self):
        schema = build_output_schema()
        text = json.dumps(schema)
        for keyword in ("pattern", "aximum", "inimum\"", "maxLength"):
            self.assertNotIn(f'"{keyword}', text.replace('"minimum_transaction"', ""))
        self.assertNotIn("requires_confirmation", text)
        self.assertEqual(
            schema["$defs"]["IntentEntities"]["properties"]["amount"]["anyOf"],
            [{"type": "number"}, {"type": "null"}],
        )

    def test_prompt_lists_every_intent(self):
        prompt = build_system_prompt(date(2026, 12, 18))
        self.assertIn("Jumat, 2026-12-18", prompt)
        for name in IntentResult.model_json_schema()["properties"]["intent"]["enum"]:
            self.assertIn(name, prompt)

    def test_clean_entities_keeps_unexpected_shapes_for_validation(self):
        self.assertEqual(clean_entities("text", "text"), "text")

    def test_intent_contract_matches_backend(self):
        root = Path(__file__).resolve().parents[2]

        def contract(path):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            aliases = {
                node.targets[0].id: ast.dump(node.value)
                for node in tree.body
                if isinstance(node, ast.Assign)
                and node.targets[0].id in {"IntentName", "ReportPeriod"}
            }
            fields = {
                node.name: {
                    item.target.id: ast.dump(item.annotation)
                    for item in node.body
                    if isinstance(item, ast.AnnAssign)
                }
                for node in tree.body
                if isinstance(node, ast.ClassDef)
                and node.name in {"IntentEntities", "OrderLineIntentEntity"}
            }
            return aliases, fields

        self.assertEqual(
            contract(root / "ai_service" / "app" / "schemas.py"),
            contract(root / "backend" / "app" / "schemas" / "telegram_intent.py"),
        )

    def test_refuses_non_local_ollama_base_urls(self):
        with self.assertRaises(ValidationError):
            AISettings(
                ollama_base_url="https://example.invalid",
                ollama_model="test-model",
                _env_file=None,
            )


if __name__ == "__main__":
    unittest.main()
