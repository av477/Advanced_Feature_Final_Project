"""Pydantic schemas for calculations."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, FiniteFloat, field_validator, model_validator

from app.calculations.types import ZERO_DIVISOR_TYPES, CalculationType


class CalculationBase(BaseModel):
    """The numbers and the operation. Shared by the create and calculate requests."""

    # FiniteFloat rejects "inf" and "nan", which aren't real inputs.
    a: FiniteFloat
    b: FiniteFloat
    type: CalculationType

    @field_validator("type", mode="before")
    @classmethod
    def normalize_type(cls, value: Any) -> Any:
        """Accept any letter case, e.g. "add", "ADD" or " Add " all mean Add."""
        if isinstance(value, str):
            for member in CalculationType:
                if member.value.lower() == value.strip().lower():
                    return member
        return value

    @model_validator(mode="after")
    def check_divisor(self) -> "CalculationBase":
        """b is the divisor for Divide and Modulus, so it can't be zero.

        (Power's rules, such as 0 to a negative power, depend on both numbers
        and are checked by the model when the result is computed.)
        """
        if self.type in ZERO_DIVISOR_TYPES and self.b == 0:
            raise ValueError(f"b must not be zero for {self.type.value}")
        return self


class CalculationCreate(CalculationBase):
    """Data needed to save a calculation for a user."""

    user_id: UUID


class CalculationUpdate(BaseModel):
    """New numbers for an existing calculation. Its type can't change."""

    a: FiniteFloat | None = None
    b: FiniteFloat | None = None

    @model_validator(mode="after")
    def check_not_empty(self) -> "CalculationUpdate":
        if self.a is None and self.b is None:
            raise ValueError("give a new value for a, b or both")
        return self


class CalculationResult(BaseModel):
    """Answer from /calculate (nothing is saved)."""

    a: float
    b: float
    type: CalculationType
    result: float


class CalculationRead(BaseModel):
    """A stored calculation as returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    type: CalculationType
    a: float
    b: float
    result: float
    created_at: datetime
    updated_at: datetime


class CalculationStats(BaseModel):
    """Usage report for the logged-in user (GET /calculations/stats).

    The averages and dates are ``null`` while the user has no calculations.
    """

    total: int
    # Every type is listed, with 0 for the ones never used.
    by_type: dict[str, int]
    # The type used most often; ties go to the type listed first. None if total is 0.
    most_used_type: CalculationType | None
    average_a: float | None
    average_b: float | None
    average_result: float | None
    first_calculation_at: datetime | None
    last_calculation_at: datetime | None
