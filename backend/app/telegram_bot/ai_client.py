import httpx
from pydantic import ValidationError

from app.config.settings import settings
from app.schemas.telegram_intent import TelegramIntentResult


class AIIntentServiceError(Exception):
    """Raised when the local AI intent service cannot complete a request."""


class AIIntentResponseError(Exception):
    """Raised when the local AI service response violates the backend contract."""


class AIIntentClient:
    async def classify(self, message: str) -> TelegramIntentResult:
        try:
            async with httpx.AsyncClient(
                timeout=settings.ai_service_timeout_seconds,
                trust_env=False,
            ) as client:
                response = await client.post(
                    f"{settings.ai_service_url}/intent",
                    json={"message": message},
                )
                response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in {422, 502}:
                raise AIIntentResponseError(
                    "Local AI produced an unusable intent"
                ) from exc
            raise AIIntentServiceError(
                "Local AI intent service request failed"
            ) from exc
        except httpx.HTTPError as exc:
            raise AIIntentServiceError(
                "Local AI intent service request failed"
            ) from exc

        try:
            return TelegramIntentResult.model_validate(response.json())
        except (ValueError, ValidationError) as exc:
            raise AIIntentResponseError(
                "Local AI intent service returned invalid data"
            ) from exc
