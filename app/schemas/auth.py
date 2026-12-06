"""Auth HTTP request and response contracts."""

import re
import uuid

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.domain.types import UserRole
from app.schemas.base import InputModel


class UserCreate(InputModel):
    """Public customer registration fields; roles cannot be supplied."""

    email: EmailStr
    name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=12, max_length=128)
    telegram_username: str | None = Field(default=None, max_length=33)

    @field_validator("telegram_username")
    @classmethod
    def normalize_telegram_username(cls, value: str | None) -> str | None:
        """Normalize an optional handle and validate the accepted username format."""
        if value is None or not value.strip():
            return None
        username = value.strip().removeprefix("@").lower()
        if not re.fullmatch(r"[a-z][a-z0-9_]{4,31}", username):
            raise ValueError(
                "Telegram username must be 5-32 letters, digits, or underscores"
            )
        return f"@{username}"


class LoginInput(InputModel):
    """Email and password submitted for session authentication."""

    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class MfaCodeInput(InputModel):
    """Bounded TOTP or recovery code submitted for administrator verification."""

    code: str = Field(min_length=1, max_length=32)


class UserOut(BaseModel):
    """Public account projection excluding credentials and MFA material."""

    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    email: EmailStr
    name: str
    role: UserRole
    telegram_username: str | None = None
    is_active: bool = True
    can_manage_tickets: bool = False
    can_manage_help_center: bool = False
