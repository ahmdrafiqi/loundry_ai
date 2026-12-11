import json
import tempfile
import unittest
from pathlib import Path

import httpx
from pydantic import SecretStr

from app.telegram_bot.telegram_api import (
    TelegramApiError,
    TelegramBotClient,
)


class TelegramApiClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_polling_text_and_document_use_mock_telegram_api(self):
        requests = []

        def respond(request):
            requests.append(request)
            return httpx.Response(
                200,
                json={"ok": True, "result": []},
                request=request,
            )

        client = TelegramBotClient(
            SecretStr("123456:fake-test-token"),
            transport=httpx.MockTransport(respond),
        )
        with tempfile.TemporaryDirectory() as temporary_directory:
            pdf_path = Path(temporary_directory) / "receipt.pdf"
            pdf_path.write_bytes(b"%PDF-1.4 test")
            try:
                updates = await client.get_updates(offset=10, timeout=1)
                await client.send_message(123, "test reply")
                await client.send_document(123, pdf_path, caption="receipt")
            finally:
                await client.close()

        self.assertEqual(updates, [])
        self.assertEqual(
            [request.url.path.rsplit("/", 1)[-1] for request in requests],
            ["getUpdates", "sendMessage", "sendDocument"],
        )
        self.assertEqual(json.loads(requests[0].content)["offset"], 10)
        self.assertEqual(json.loads(requests[1].content)["text"], "test reply")
        self.assertIn(b"%PDF-1.4 test", requests[2].content)

    async def test_telegram_api_errors_do_not_echo_the_bot_token(self):
        def reject(request):
            return httpx.Response(
                500,
                json={"ok": False, "description": "request failed"},
                request=request,
            )

        client = TelegramBotClient(
            SecretStr("123456:fake-test-token"),
            transport=httpx.MockTransport(reject),
        )
        try:
            with self.assertRaises(TelegramApiError) as raised:
                await client.send_message(123, "test")
        finally:
            await client.close()

        self.assertNotIn("fake-test-token", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
