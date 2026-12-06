"""Calculation types and errors, shared by the models and the schemas."""

from enum import Enum


class CalculationType(str, Enum):
    """The calculation types the API accepts. Each value is also the
    ``polymorphic_identity`` of one SQLAlchemy subclass."""

    ADD = "Add"
    SUB = "Sub"
    MULTIPLY = "Multiply"
    DIVIDE = "Divide"
    # Added for the final project.
    POWER = "Power"
    MODULUS = "Modulus"


# Types whose second operand ``b`` must never be zero.
ZERO_DIVISOR_TYPES = (CalculationType.DIVIDE, CalculationType.MODULUS)


class CalculationError(ValueError):
    """Raised when a calculation can't produce a valid number."""
