from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field, field_validator


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=12, max_length=128)
    display_name: str | None = Field(default=None, max_length=120)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class UserView(BaseModel):
    id: UUID
    email: str | None
    display_name: str | None
    role: str
    created_at: datetime

    model_config = {"from_attributes": True}


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserView


class SearchRequest(BaseModel):
    module: Literal[
        "username", "social", "domain", "website", "email_exposure", "phone_directory",
        "company", "breach_notification", "web_mentions", "metadata", "image_reverse"
    ]
    target: str = Field(min_length=1, max_length=512)
    authorized_asset: bool = False

    @field_validator("target")
    @classmethod
    def strip_target(cls, value: str) -> str:
        return value.strip()


class SearchView(BaseModel):
    id: UUID
    module: str
    target_label: str
    status: str
    results: list[dict[str, Any]]
    error_summary: str | None
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None

    model_config = {"from_attributes": True}


class IntegrationView(BaseModel):
    provider: str
    enabled: bool
    configured: bool
    updated_at: datetime | None = None


class IntegrationUpdate(BaseModel):
    enabled: bool = True
    secret: str | None = Field(default=None, max_length=8192)


class AdminUserUpdate(BaseModel):
    role: Literal["user", "admin"] | None = None
    is_active: bool | None = None


class TelegramLinkRequest(BaseModel):
    telegram_user_id: int
    display_name: str | None = Field(default=None, max_length=120)


class TelegramClaimRequest(BaseModel):
    telegram_user_id: int
    code: str = Field(min_length=12, max_length=12, pattern=r"^[0-9A-Fa-f]{12}$")
    display_name: str | None = Field(default=None, max_length=120)


class DeleteAccountRequest(BaseModel):
    password: str = Field(min_length=1, max_length=128)

