import json
import unittest

import httpx
from pydantic import ValidationError

from app.ollama_client import (
    OllamaConfigurationError,
    OllamaIntentClient,
    OllamaResponseError,
    OllamaUnavailable,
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
        self.assertIn("Keep a multi-word service name together", system_prompt)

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

    def test_refuses_non_local_ollama_base_urls(self):
        with self.assertRaises(ValidationError):
            AISettings(
                ollama_base_url="https://example.invalid",
                ollama_model="test-model",
                _env_file=None,
            )


if __name__ == "__main__":
    unittest.main()
