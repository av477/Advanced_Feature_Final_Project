"""Unit tests for the final project's new calculation types: Power and Modulus.

No database needed: these check the math, the error rules, the factory, the
text expression and the Pydantic schema.
"""

import uuid

import pytest
from pydantic import ValidationError

from app.calculations import CalculationError, CalculationType
from app.models import Calculation, Modulus, Power
from app.schemas import CalculationBase, CalculationCreate

pytestmark = pytest.mark.unit


# ----- Factory ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("calculation_type", "expected_class"),
    [
        (CalculationType.POWER, Power),
        ("Power", Power),
        (CalculationType.MODULUS, Modulus),
        ("Modulus", Modulus),
    ],
)
def test_factory_builds_new_subclasses(calculation_type, expected_class):
    calc = Calculation.create(calculation_type, 2, 3)
    assert type(calc) is expected_class
    assert calc.type == expected_class.__mapper_args__["polymorphic_identity"]


# ----- Power -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("a", "b", "expected"),
    [
        (2, 10, 1024),
        (2, -1, 0.5),         # negative exponent = 1 / a^|b|
        (9, 0.5, 3),          # fractional exponent = root
        (-2, 3, -8),          # negative base, odd whole exponent
        (-2, 2, 4),           # negative base, even whole exponent
        (-8, -1, -0.125),
        (5, 0, 1),            # anything to the power 0 is 1
        (0, 0, 1),            # Python's (and IEEE's) convention
        (0, 5, 0),
        (1.5, 2, 2.25),
        (10, -400, 0),        # tiny results round to 0, which is fine
    ],
)
def test_power_results(a, b, expected):
    assert Calculation.create("Power", a, b).result == pytest.approx(expected)


@pytest.mark.parametrize("b", [-1, -0.5, -100])
def test_power_zero_to_negative_is_rejected(b):
    with pytest.raises(CalculationError, match="Cannot raise 0 to a negative power"):
        Calculation.create("Power", 0, b)


@pytest.mark.parametrize(("a", "b"), [(-8, 0.5), (-2, 1.5), (-0.5, 1 / 3)])
def test_power_negative_base_fractional_exponent_is_rejected(a, b):
    with pytest.raises(CalculationError, match="whole-number power"):
        Calculation.create("Power", a, b)


@pytest.mark.parametrize(("a", "b"), [(10, 400), (1e308, 2), (-10, 401)])
def test_power_result_too_large_is_rejected(a, b):
    with pytest.raises(CalculationError, match="too large"):
        Calculation.create("Power", a, b)


def test_power_compute_uses_new_numbers():
    """Editing a Power calculation recomputes with the same rules."""
    calc = Calculation.create("Power", 2, 3)
    assert calc.compute(3, 2) == 9
    with pytest.raises(CalculationError, match="negative power"):
        calc.compute(0, -2)


# ----- Modulus -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("a", "b", "expected"),
    [
        (17, 5, 2),
        (10, 2, 0),
        (3, 10, 3),           # a smaller than b: a itself
        (5.5, 2, 1.5),        # works with decimals
        (10, 2.5, 0),
        (0, 7, 0),
        (-7, 3, 2),           # result has the sign of b
        (7, -3, -2),
        (-7, -3, -1),
    ],
)
def test_modulus_results(a, b, expected):
    assert Calculation.create("Modulus", a, b).result == pytest.approx(expected)


@pytest.mark.parametrize("zero", [0, 0.0, -0.0])
def test_modulus_by_zero_is_rejected_by_the_model(zero):
    with pytest.raises(CalculationError, match="Cannot take the modulus by zero"):
        Calculation.create("Modulus", 5, zero)


# ----- Text expression (hybrid property, Python side) --------------------------------


@pytest.mark.parametrize(
    ("calculation_type", "a", "b", "expected"),
    [
        ("Power", 2, 10, "2 ^ 10"),
        ("Power", 9, 0.5, "9 ^ 0.5"),
        ("Modulus", 17, 5, "17 % 5"),
        ("Modulus", -7, 3, "-7 % 3"),
    ],
)
def test_expression(calculation_type, a, b, expected):
    assert Calculation.create(calculation_type, a, b).expression == expected


def test_repr_names_new_subclasses():
    # math.pow always returns a float, so the result shows as 8.0.
    assert repr(Calculation.create("Power", 2, 3)) == "<Power id=None 2 ^ 3 = 8.0>"
    assert repr(Calculation.create("Modulus", 7, 4)) == "<Modulus id=None 7 % 4 = 3>"


# ----- Pydantic schema -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Power", CalculationType.POWER),
        ("power", CalculationType.POWER),
        (" MODULUS ", CalculationType.MODULUS),
        ("modulus", CalculationType.MODULUS),
    ],
)
def test_schema_accepts_new_types_in_any_case(raw, expected):
    assert CalculationBase(a=2, b=3, type=raw).type is expected


@pytest.mark.parametrize("zero", [0, 0.0, "0", -0.0])
def test_schema_rejects_modulus_by_zero(zero):
    with pytest.raises(ValidationError, match="b must not be zero for Modulus"):
        CalculationCreate(a=5, b=zero, type="Modulus", user_id=uuid.uuid4())


def test_schema_divide_message_is_unchanged():
    with pytest.raises(ValidationError, match="b must not be zero for Divide"):
        CalculationBase(a=5, b=0, type="Divide")


def test_schema_allows_zero_exponent():
    assert CalculationBase(a=5, b=0, type="Power").b == 0
