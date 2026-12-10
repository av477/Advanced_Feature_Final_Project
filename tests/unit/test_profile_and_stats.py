"""Unit tests for the two newest features (no database needed):

* User Profile & Password Change: the ProfileUpdate / PasswordChange schemas
  and the token version that logs out old tokens after a password change.
* Report/History: ``summarize()``, which turns per-type totals into the report.
"""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import jwt
import pytest
from pydantic import ValidationError

from app.auth.tokens import InvalidTokenError, create_access_token, read_access_token
from app.config import get_settings
from app.operations.stats import TypeSummary, summarize
from app.schemas import PasswordChange, ProfileUpdate

pytestmark = pytest.mark.unit

T0 = datetime(2026, 1, 1, tzinfo=UTC)


# ----- ProfileUpdate ---------------------------------------------------------------


def test_profile_update_lowercases_and_strips():
    changes = ProfileUpdate(username="  New.Name ", email=" NEW@Example.COM ")
    assert changes.username == "new.name"
    assert changes.email == "new@example.com"


@pytest.mark.parametrize("data", [{"username": "only_name"}, {"email": "only@example.com"}])
def test_profile_update_accepts_one_field(data):
    changes = ProfileUpdate(**data)
    assert changes.model_dump(exclude_none=True) == data


@pytest.mark.parametrize(
    ("data", "error"),
    [
        ({}, "give a new username, email or both"),
        ({"username": None, "email": None}, "give a new username, email or both"),
        ({"username": "ab"}, "at least 3 characters"),
        ({"username": "x" * 51}, "at most 50 characters"),
        ({"username": "has space"}, "should match pattern"),
        ({"email": "not-an-email"}, "valid email address"),
        ({"username": "fine_name", "password": "Secret123"}, "Extra inputs are not permitted"),
    ],
)
def test_profile_update_rejects_bad_input(data, error):
    with pytest.raises(ValidationError, match=error):
        ProfileUpdate(**data)


# ----- PasswordChange --------------------------------------------------------------


def test_password_change_accepts_a_strong_new_password():
    body = PasswordChange(
        current_password="Secret123", new_password="Better456", confirm_password="Better456"
    )
    assert body.new_password == "Better456"


def test_password_change_confirm_is_optional():
    assert PasswordChange(current_password="Secret123", new_password="Better456")


@pytest.mark.parametrize(
    ("data", "error"),
    [
        ({"current_password": "", "new_password": "Better456"}, "at least 1 character"),
        ({"current_password": "Secret123", "new_password": "Ab1"}, "at least 8 characters"),
        ({"current_password": "Secret123", "new_password": "alllower1"}, "uppercase"),
        ({"current_password": "Secret123", "new_password": "ALLUPPER1"}, "lowercase"),
        ({"current_password": "Secret123", "new_password": "NoDigitsHere"}, "digit"),
        (
            {"current_password": "Secret123", "new_password": "Better456",
             "confirm_password": "Better457"},
            "passwords do not match",
        ),
        (
            {"current_password": "Secret123", "new_password": "Secret123"},
            "must be different from the current password",
        ),
    ],
)
def test_password_change_rejects_bad_input(data, error):
    with pytest.raises(ValidationError, match=error):
        PasswordChange(**data)


# ----- Token version ---------------------------------------------------------------


def test_token_carries_its_version():
    user_id = uuid.uuid4()
    assert read_access_token(create_access_token(user_id, version=3)) == (user_id, 3)


def test_token_version_defaults_to_zero():
    user_id = uuid.uuid4()
    assert read_access_token(create_access_token(user_id)) == (user_id, 0)


def test_token_without_ver_claim_counts_as_version_zero():
    # Tokens issued before the feature existed have no "ver" claim.
    user_id = uuid.uuid4()
    token = jwt.encode(
        {"sub": str(user_id), "exp": 9999999999}, get_settings().jwt_secret_key, algorithm="HS256"
    )
    assert read_access_token(token) == (user_id, 0)


@pytest.mark.parametrize("bad_version", ["1", 1.5, True, None, [1]])
def test_token_with_bad_version_is_rejected(bad_version):
    token = jwt.encode(
        {"sub": str(uuid.uuid4()), "exp": 9999999999, "ver": bad_version},
        get_settings().jwt_secret_key,
        algorithm="HS256",
    )
    with pytest.raises(InvalidTokenError):
        read_access_token(token)


# ----- summarize() (Report/History) ------------------------------------------------


def row(type_, count, sum_a, sum_b, sum_result, first=T0, last=T0):
    return TypeSummary(type_, count, Decimal(sum_a), Decimal(sum_b), Decimal(sum_result),
                       first, last)


ALL_TYPES = ["Add", "Sub", "Multiply", "Divide", "Power", "Modulus"]


def test_summary_of_no_calculations():
    stats = summarize([])
    assert stats.total == 0
    assert stats.by_type == dict.fromkeys(ALL_TYPES, 0)
    assert stats.most_used_type is None
    assert stats.average_a is None
    assert stats.average_b is None
    assert stats.average_result is None
    assert stats.first_calculation_at is None
    assert stats.last_calculation_at is None


def test_summary_of_one_type():
    # Two Adds: 2 + 3 = 5 and 4 + 5 = 9
    stats = summarize([row("Add", 2, 6, 8, 14, T0, T0 + timedelta(hours=1))])
    assert stats.total == 2
    assert stats.by_type == {**dict.fromkeys(ALL_TYPES, 0), "Add": 2}
    assert stats.most_used_type == "Add"
    assert (stats.average_a, stats.average_b, stats.average_result) == (3.0, 4.0, 7.0)
    assert stats.first_calculation_at == T0
    assert stats.last_calculation_at == T0 + timedelta(hours=1)


def test_summary_of_several_types():
    stats = summarize([
        row("Multiply", 1, 3, 4, 12, T0 + timedelta(days=2), T0 + timedelta(days=2)),
        row("Divide", 2, 10, 4, 7, T0 + timedelta(days=1), T0 + timedelta(days=3)),
    ])
    assert stats.total == 3
    assert stats.by_type["Multiply"] == 1
    assert stats.by_type["Divide"] == 2
    assert stats.most_used_type == "Divide"
    assert stats.average_a == pytest.approx(13 / 3)
    assert stats.average_b == pytest.approx(8 / 3)
    assert stats.average_result == pytest.approx(19 / 3)
    assert stats.first_calculation_at == T0 + timedelta(days=1)
    assert stats.last_calculation_at == T0 + timedelta(days=3)


def test_by_type_lists_every_type_in_order():
    stats = summarize([row("Modulus", 1, 7, 3, 1)])
    assert list(stats.by_type) == ALL_TYPES


def test_tie_goes_to_the_type_listed_first():
    stats = summarize([row("Power", 2, 4, 4, 8), row("Sub", 2, 4, 2, 2)])
    assert stats.most_used_type == "Sub"


def test_huge_sums_do_not_overflow():
    # Two values near the float limit: their sum is too big for a float,
    # but the average still fits.
    big = Decimal("1.5e308")
    stats = summarize([row("Add", 2, big * 2, 0, big * 2)])
    assert stats.average_a == pytest.approx(1.5e308)
    assert stats.average_result == pytest.approx(1.5e308)


def test_negative_values_average_correctly():
    stats = summarize([row("Sub", 4, -10, 2, -12)])
    assert (stats.average_a, stats.average_b, stats.average_result) == (-2.5, 0.5, -3.0)
