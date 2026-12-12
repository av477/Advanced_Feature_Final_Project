"""Shared test setup."""

import os

import pytest

# Fewer bcrypt rounds keep the test suite fast; production uses the default (12).
# Must be set before app.config is first imported.
os.environ.setdefault("BCRYPT_ROUNDS", "4")


@pytest.fixture(autouse=True)
def reset_rate_limits():
    """Start every test with empty rate-limit counters.

    All test requests come from the same client address, so without this the
    sign-ups of earlier tests would use up the limit for later ones.
    """
    from app.auth import rate_limit

    rate_limit.reset_all()
    yield
    rate_limit.reset_all()
