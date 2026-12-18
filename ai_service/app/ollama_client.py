import json
from typing import Any

import httpx
from pydantic import ValidationError

from app.prompt import (
    build_output_schema,
    build_system_prompt,
    clean_entities,
    normalize_amounts,
)
from app.schemas import IntentResult
from app.settings import AISettings, settings


class OllamaUnavailable(Exception):
    """Raised when the configured local Ollama server cannot be reached."""


class OllamaConfigurationError(Exception):
    """Raised when Ollama has not been configured for intent extraction."""


class OllamaResponseError(Exception):
    """Raised when Ollama returns content outside the intent contract."""


class OllamaIntentClient:
    def __init__(
        self,
        config: AISettings | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.config = config or settings
        self.transport = transport

    async def classify(self, message: str) -> IntentResult:
        if not self.config.ollama_model:
            raise OllamaConfigurationError("OLLAMA_MODEL is not configured")

        message = normalize_amounts(message)
        payload = {
            "model": self.config.ollama_model,
            "stream": False,
            "format": build_output_schema(),
            # Extraction should give the same answer for the same message.
            "options": {"temperature": 0, "num_ctx": 4096},
            "keep_alive": "30m",
            "messages": [
                {"role": "system", "content": build_system_prompt()},
                {"role": "user", "content": message},
            ],
        }
        try:
            async with httpx.AsyncClient(
                timeout=self.config.ollama_timeout_seconds,
                transport=self.transport,
                trust_env=False,
            ) as client:
                response = await client.post(
                    f"{self.config.ollama_base_url}/api/chat",
                    json=payload,
                )
                response.raise_for_status()
        except httpx.HTTPError as exc:
            raise OllamaUnavailable("Local Ollama request failed") from exc

        try:
            response_data: Any = response.json()
            content = response_data["message"]["content"]
            if not isinstance(content, str):
                raise TypeError("Ollama content must be text")
            raw_intent = json.loads(content)
            if isinstance(raw_intent, dict):
                raw_intent["entities"] = clean_entities(
                    raw_intent.get("entities") or {}, message
                )
            return IntentResult.model_validate(raw_intent)
        except (KeyError, TypeError, ValueError, ValidationError) as exc:
            raise OllamaResponseError(
                "Ollama returned invalid structured intent data"
            ) from exc