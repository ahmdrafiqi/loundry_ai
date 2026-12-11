from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    database_url: str
    jwt_secret_key: SecretStr
    jwt_algorithm: Literal["HS256"] = "HS256"
    jwt_access_token_expire_minutes: int = Field(default=30, gt=0)
    receipt_storage_dir: Path = PROJECT_ROOT / "storage" / "receipts"
    telegram_bot_token: SecretStr | None = None
    telegram_confirmation_ttl_seconds: int = Field(default=180, gt=0, le=3600)
    telegram_max_message_length: int = Field(default=4000, ge=1, le=4096)
    telegram_poll_timeout_seconds: int = Field(default=25, ge=0, le=50)
    telegram_update_state_file: Path = (
        PROJECT_ROOT / "storage" / "telegram-bot" / "offset.txt"
    )
    telegram_update_dedup_capacity: int = Field(default=10000, gt=0)
    ai_service_url: str = "http://127.0.0.1:8001"
    ai_service_timeout_seconds: float = Field(default=35, gt=0, le=300)

    @field_validator("jwt_secret_key")
    @classmethod
    def validate_jwt_secret_key(cls, value: SecretStr) -> SecretStr:
        secret = value.get_secret_value()
        if len(secret.encode("utf-8")) < 32 or "replace-with" in secret.lower():
            raise ValueError(
                "JWT_SECRET_KEY must be replaced with a random value of at least 32 bytes"
            )
        return value

    @field_validator("receipt_storage_dir", mode="before")
    @classmethod
    def resolve_receipt_storage_dir(cls, value: str | Path) -> Path:
        path = Path(value).expanduser()
        if not path.is_absolute():
            path = PROJECT_ROOT / path
        return path.resolve()

    @field_validator("telegram_update_state_file", mode="before")
    @classmethod
    def resolve_telegram_state_file(cls, value: str | Path) -> Path:
        path = Path(value).expanduser()
        if not path.is_absolute():
            path = PROJECT_ROOT / path
        return path.resolve()

    @field_validator("telegram_bot_token", mode="before")
    @classmethod
    def normalize_telegram_bot_token(
        cls,
        value: str | SecretStr | None,
    ) -> str | SecretStr | None:
        if value is None:
            return None
        token = value.get_secret_value() if isinstance(value, SecretStr) else value
        if not token.strip() or token.strip().lower().startswith("replace-with"):
            return None
        return value

    @field_validator("ai_service_url")
    @classmethod
    def validate_ai_service_url(cls, value: str) -> str:
        parsed = urlparse(value)
        if (
            parsed.scheme != "http"
            or parsed.hostname not in {"localhost", "127.0.0.1", "::1"}
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("AI_SERVICE_URL must point to a local HTTP service")
        return value.rstrip("/")

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )


settings = Settings()
