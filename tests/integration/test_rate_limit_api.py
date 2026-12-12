"""Rate limits on login, sign-up and password change, through the real routes
and database. (Counters are reset before every test by tests/conftest.py.)"""

import pytest

from app.auth import rate_limit
from app.auth.security import verify_password
from app.models import User

pytestmark = pytest.mark.integration

PASSWORD = "Secret123"


@pytest.fixture
def account(client):
    """A registered account; returns its email."""
    email = "ratelimit@example.com"
    response = client.post("/register", json={"email": email, "password": PASSWORD})
    assert response.status_code == 201
    return email


def login(client, email, password):
    return client.post("/login", json={"email": email, "password": password})


def fail_logins(client, email, times):
    for _ in range(times):
        assert login(client, email, "Wrong-pass1").status_code == 401


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock(monkeypatch):
    """Control the time of every limiter."""
    fake = FakeClock()
    for limiter in rate_limit.limiters.values():
        monkeypatch.setattr(limiter, "_clock", fake)
    return fake


# ----- Login ------------------------------------------------------------------


def test_five_failures_then_429_even_with_the_right_password(client, account):
    fail_logins(client, account, 5)

    response = login(client, account, PASSWORD)

    assert response.status_code == 429
    assert int(response.headers["retry-after"]) > 0
    assert response.json()["detail"].startswith("Too many failed login attempts")


def test_four_failures_are_still_allowed(client, account):
    fail_logins(client, account, 4)
    assert login(client, account, PASSWORD).status_code == 200


def test_success_clears_the_failures(client, account):
    fail_logins(client, account, 4)
    assert login(client, account, PASSWORD).status_code == 200
    fail_logins(client, account, 4)
    assert login(client, account, PASSWORD).status_code == 200


def test_block_ends_when_the_window_passes(client, account, clock):
    fail_logins(client, account, 5)
    assert login(client, account, PASSWORD).status_code == 429

    clock.now += 299
    assert login(client, account, PASSWORD).status_code == 429
    clock.now += 1
    assert login(client, account, PASSWORD).status_code == 200


def test_blocked_attempts_do_not_extend_the_block(client, account, clock):
    fail_logins(client, account, 5)
    for _ in range(10):
        clock.now += 20
        assert login(client, account, "Wrong-pass1").status_code == 429

    clock.now = 300
    assert login(client, account, PASSWORD).status_code == 200


def test_the_block_is_per_account(client, account):
    other = client.post("/register", json={"email": "other@example.com", "password": PASSWORD})
    assert other.status_code == 201
    fail_logins(client, account, 5)

    assert login(client, "other@example.com", PASSWORD).status_code == 200


def test_email_case_and_spaces_do_not_dodge_the_limit(client, account):
    fail_logins(client, account, 5)
    assert login(client, "  RATELIMIT@Example.com ", PASSWORD).status_code in (400, 429)
    assert login(client, "RATELIMIT@EXAMPLE.COM", PASSWORD).status_code == 429


def test_twenty_failures_on_different_accounts_block_the_address(client, account):
    for number in range(20):
        assert login(client, f"nobody{number}@example.com", "Wrong-pass1").status_code == 401

    assert login(client, account, PASSWORD).status_code == 429


def test_older_users_login_route_is_limited_too(client, make_user):
    make_user("olduser")
    for _ in range(5):
        response = client.post("/users/login", json={"username": "olduser", "password": "Nope1234"})
        assert response.status_code == 401

    response = client.post("/users/login", json={"username": "olduser", "password": PASSWORD})
    assert response.status_code == 429


# ----- Sign-up -----------------------------------------------------------------


def test_ten_signups_per_address_then_429(client):
    for number in range(10):
        response = client.post(
            "/register", json={"email": f"new{number}@example.com", "password": PASSWORD}
        )
        assert response.status_code == 201

    response = client.post("/register", json={"email": "one-more@example.com", "password": PASSWORD})
    assert response.status_code == 429
    assert "new accounts" in response.json()["detail"]


def test_both_signup_routes_share_the_limit(client):
    for number in range(5):
        assert client.post(
            "/register", json={"email": f"a{number}@example.com", "password": PASSWORD}
        ).status_code == 201
        assert client.post(
            "/users/register",
            json={"username": f"user_b{number}", "email": f"b{number}@example.com", "password": PASSWORD},
        ).status_code == 201

    response = client.post(
        "/users/register", json={"username": "user_c", "email": "c@example.com", "password": PASSWORD}
    )
    assert response.status_code == 429


def test_blocked_signup_creates_no_account(client, db_session):
    for number in range(10):
        client.post("/register", json={"email": f"n{number}@example.com", "password": PASSWORD})

    client.post("/register", json={"email": "blocked@example.com", "password": PASSWORD})

    assert db_session.query(User).filter_by(email="blocked@example.com").first() is None


# ----- Password change ---------------------------------------------------------


def change(client, user, current, new="Better456"):
    return client.post(
        "/users/me/password",
        json={"current_password": current, "new_password": new},
        headers=user["headers"],
    )


def test_five_wrong_current_passwords_then_429(client, db_session, make_user):
    user = make_user()
    for _ in range(5):
        assert change(client, user, "Wrong-pass1").status_code == 400

    response = change(client, user, PASSWORD)

    assert response.status_code == 429
    assert response.json()["detail"].startswith("Too many wrong current passwords")
    # The password was not changed.
    stored = db_session.get(User, user["id"])
    db_session.refresh(stored)
    assert verify_password(PASSWORD, stored.password_hash)


def test_password_change_block_is_per_user(client, make_user):
    alice, bob = make_user("alice"), make_user("bob")
    for _ in range(5):
        change(client, alice, "Wrong-pass1")

    assert change(client, bob, PASSWORD).status_code == 200
