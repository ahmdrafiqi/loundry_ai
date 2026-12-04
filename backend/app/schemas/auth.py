from typing import Literal

from pydantic import EmailStr, Field, SecretStr

from app.schemas.admin import AdminResponse
from app.schemas.base import Schema


class AdminLoginRequest(Schema):
    email: EmailStr
    password: SecretStr = Field(min_length=1, max_length=255)


class TokenResponse(Schema):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    admin: AdminResponse
