"""Pydantic schemas: what the API accepts and what it returns."""

import re
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from app.auth.security import BCRYPT_MAX_BYTES
from app.schemas.calculation import CalculationRead

USERNAME_PATTERN = r"^[A-Za-z0-9_.-]+$"
PASSWORD_MIN_LENGTH = 8


def check_password_strength(value: str) -> str:
    """Shared password rule: 8+ characters (checked by the field), at most 72
    bytes (bcrypt's limit), with an uppercase letter, a lowercase letter and a digit."""
    if len(value.encode("utf-8")) > BCRYPT_MAX_BYTES:
        raise ValueError(f"password must be at most {BCRYPT_MAX_BYTES} bytes")
    missing = [
        label
        for label, pattern in (
            ("an uppercase letter", r"[A-Z]"),
            ("a lowercase letter", r"[a-z]"),
            ("a digit", r"\d"),
        )
        if not re.search(pattern, value)
    ]
    if missing:
        raise ValueError("password must contain " + ", ".join(missing))
    return value


class UserCreate(BaseModel):
    """Data required to register a new user."""

    model_config = ConfigDict(str_strip_whitespace=True)

    username: str = Field(min_length=3, max_length=50, pattern=USERNAME_PATTERN)
    email: EmailStr
    password: str = Field(min_length=PASSWORD_MIN_LENGTH)

    @field_validator("username")
    @classmethod
    def normalize_username(cls, value: str) -> str:
        return value.lower()

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.lower()

    @field_validator("password")
    @classmethod
    def check_password_strength(cls, value: str) -> str:
        return check_password_strength(value)


class UserRead(BaseModel):
    """User details returned by the API. ``password_hash`` is deliberately absent."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    username: str
    email: EmailStr
    created_at: datetime


class UserLogin(BaseModel):
    """Login credentials. ``username`` may also be the account's email address."""

    username: str = Field(min_length=1)
    password: str = Field(min_length=1)


class Token(BaseModel):
    """Answer from POST /users/login: a bearer token plus who it belongs to."""

    access_token: str
    token_type: str = "bearer"
    expires_in: int  # seconds until the token expires
    user: UserRead


class RegisterRequest(BaseModel):
    """Body of POST /register (the register.html page).

    Only the email and password are required. Without a ``username`` one is
    made from the part of the email before the "@".
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    email: EmailStr
    password: str = Field(min_length=PASSWORD_MIN_LENGTH)
    confirm_password: str | None = None
    username: str | None = Field(
        default=None, min_length=3, max_length=50, pattern=USERNAME_PATTERN
    )

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.lower()

    @field_validator("username")
    @classmethod
    def normalize_username(cls, value: str | None) -> str | None:
        return value.lower() if value is not None else None

    @field_validator("password")
    @classmethod
    def check_password_strength(cls, value: str) -> str:
        return check_password_strength(value)

    @model_validator(mode="after")
    def passwords_match(self) -> "RegisterRequest":
        if self.confirm_password is not None and self.confirm_password != self.password:
            raise ValueError("passwords do not match")
        return self


class LoginRequest(BaseModel):
    """Body of POST /login (the login.html page). ``email`` may also be a username."""

    email: str = Field(min_length=1)
    password: str = Field(min_length=1)


class UserCalculations(UserRead):
    """A user together with their calculations (GET /users/{id}/calculations)."""

    calculation_count: int
    calculations: list[CalculationRead]


# ----- Profile and password change (final project) ---------------------------


class ProfileUpdate(BaseModel):
    """Body of PATCH /users/me: a new username, a new email, or both."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    username: str | None = Field(
        default=None, min_length=3, max_length=50, pattern=USERNAME_PATTERN
    )
    email: EmailStr | None = None

    @field_validator("username", "email")
    @classmethod
    def lowercase(cls, value: str | None) -> str | None:
        return value.lower() if value is not None else None

    @model_validator(mode="after")
    def check_not_empty(self) -> "ProfileUpdate":
        if self.username is None and self.email is None:
            raise ValueError("give a new username, email or both")
        return self


class PasswordChange(BaseModel):
    """Body of POST /users/me/password.

    The current password proves it's really the account owner (a stolen,
    still-valid token alone isn't enough). The new password must follow the
    same strength rules as registration and differ from the current one.
    """

    current_password: str = Field(min_length=1)
    new_password: str = Field(min_length=PASSWORD_MIN_LENGTH)
    confirm_password: str | None = None

    @field_validator("new_password")
    @classmethod
    def check_password_strength(cls, value: str) -> str:
        return check_password_strength(value)

    @model_validator(mode="after")
    def check_new_password(self) -> "PasswordChange":
        if self.confirm_password is not None and self.confirm_password != self.new_password:
            raise ValueError("passwords do not match")
        if self.new_password == self.current_password:
            raise ValueError("new password must be different from the current password")
        return self


class Message(BaseModel):
    """A plain confirmation, e.g. ``{"detail": "Password changed..."}``."""

    detail: str
