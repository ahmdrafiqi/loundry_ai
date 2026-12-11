from pathlib import Path
from typing import Any

import httpx
from pydantic import SecretStr


class TelegramApiError(Exception):
    """Raised when the Telegram Bot API cannot complete a request."""


class TelegramPollingConflict(TelegramApiError):
    """Raised when another process is already polling this bot token."""


class TelegramBotClient:
    def __init__(
        self,
        token: SecretStr,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_url = (
            f"https://api.telegram.org/bot{token.get_secret_value()}"
        )
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(40),
            transport=transport,
            trust_env=False,
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def _post(
        self,
        method: str,
        *,
        data: dict[str, Any],
        files: dict[str, Any] | None = None,
        timeout: float | None = None,
    ) -> Any:
        request_options: dict[str, Any] = {
            "data": data if files else None,
            "json": data if files is None else None,
            "files": files,
        }
        if timeout is not None:
            request_options["timeout"] = timeout
        try:
            response = await self._client.post(
                f"{self._api_url}/{method}",
                **request_options,
            )
        except httpx.HTTPError:
            raise TelegramApiError("Telegram API request failed") from None

        if response.status_code == 409 and method == "getUpdates":
            raise TelegramPollingConflict(
                "Another process is already polling this bot"
            )
        if not response.is_success:
            raise TelegramApiError("Telegram API rejected the request")
        try:
            payload = response.json()
        except ValueError:
            raise TelegramApiError("Telegram API returned invalid data") from None
        if (
            not isinstance(payload, dict)
            or payload.get("ok") is not True
            or "result" not in payload
        ):
            raise TelegramApiError("Telegram API returned an unsuccessful response")
        return payload["result"]

    async def get_updates(
        self,
        *,
        offset: int | None,
        timeout: int,
    ) -> list[dict[str, Any]]:
        data: dict[str, Any] = {
            "timeout": timeout,
            "allowed_updates": ["message"],
        }
        if offset is not None:
            data["offset"] = offset
        result = await self._post(
            "getUpdates",
            data=data,
            timeout=timeout + 10,
        )
        if not isinstance(result, list):
            raise TelegramApiError("Telegram API returned an invalid update list")
        return result

    async def send_message(self, chat_id: int, text: str) -> None:
        await self._post(
            "sendMessage",
            data={"chat_id": chat_id, "text": text},
        )

    async def send_document(
        self,
        chat_id: int,
        file_path: Path,
        *,
        caption: str | None = None,
    ) -> None:
        data: dict[str, Any] = {"chat_id": chat_id}
        if caption:
            data["caption"] = caption[:1024]
        try:
            with file_path.open("rb") as document:
                await self._post(
                    "sendDocument",
                    data=data,
                    files={
                        "document": (
                            file_path.name,
                            document,
                            "application/pdf",
                        )
                    },
                )
        except OSError:
            raise TelegramApiError("Receipt PDF is not available") from None
