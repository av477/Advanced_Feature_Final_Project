"""Unit tests for the sliding-window rate limiter. A fake clock replaces real
time, so the tests can "wait" five minutes instantly. No database needed."""

import pytest
from starlette.requests import Request

from app.auth import rate_limit
from app.auth.rate_limit import RateLimiter, client_ip, too_many_requests

pytestmark = pytest.mark.unit


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def limiter(clock):
    return RateLimiter(limit=3, window=60, clock=clock)


def test_allows_up_to_the_limit(limiter):
    for _ in range(3):
        assert limiter.retry_after("k") == 0
        limiter.hit("k")
    assert limiter.retry_after("k") > 0


def test_retry_after_counts_down_to_when_the_oldest_event_expires(limiter, clock):
    limiter.hit("k")          # t = 1000
    clock.now += 10
    limiter.hit("k")          # t = 1010
    limiter.hit("k")
    assert limiter.retry_after("k") == 50   # the first hit leaves at t = 1060

    clock.now += 49.5
    assert limiter.retry_after("k") == 1    # never 0 while still blocked


def test_window_slides(limiter, clock):
    limiter.hit("k")
    clock.now += 30
    limiter.hit("k")
    limiter.hit("k")
    assert limiter.retry_after("k") > 0

    clock.now += 30           # the first hit is now exactly 60 s old: gone
    assert limiter.retry_after("k") == 0
    limiter.hit("k")
    assert limiter.retry_after("k") > 0     # the two from t+30 still count


def test_keys_are_counted_separately(limiter):
    for _ in range(3):
        limiter.hit("alice")
    assert limiter.retry_after("alice") > 0
    assert limiter.retry_after("bob") == 0


def test_reset_one_key(limiter):
    for _ in range(3):
        limiter.hit("alice")
        limiter.hit("bob")
    limiter.reset("alice")
    assert limiter.retry_after("alice") == 0
    assert limiter.retry_after("bob") > 0


def test_reset_everything(limiter):
    for _ in range(3):
        limiter.hit("alice")
        limiter.hit("bob")
    limiter.reset()
    assert limiter.retry_after("alice") == 0
    assert limiter.retry_after("bob") == 0


def test_expired_keys_are_forgotten(limiter, clock):
    limiter.hit("k")
    clock.now += 61
    assert limiter.retry_after("k") == 0
    assert "k" not in limiter._events


def test_many_stale_keys_are_pruned(clock, monkeypatch):
    monkeypatch.setattr(RateLimiter, "_PRUNE_THRESHOLD", 5)
    limiter = RateLimiter(limit=1, window=10, clock=clock)
    for number in range(6):
        limiter.hit(f"old-{number}")
    clock.now += 11
    limiter.hit("new")
    assert set(limiter._events) == {"new"}


@pytest.mark.parametrize(("limit", "window"), [(0, 60), (-1, 60), (3, 0), (3, -5)])
def test_bad_settings_are_rejected(limit, window):
    with pytest.raises(ValueError):
        RateLimiter(limit=limit, window=window)


# ----- Helpers used by the routes ----------------------------------------------


@pytest.mark.parametrize(
    ("seconds", "wait"),
    [(1, "1 seconds"), (59, "59 seconds"), (60, "1 minute"), (61, "2 minutes"), (300, "5 minutes")],
)
def test_429_message_and_retry_after_header(seconds, wait):
    error = too_many_requests(seconds, "failed login attempts")

    assert error.status_code == 429
    assert error.detail == f"Too many failed login attempts. Please try again in {wait}."
    assert error.headers == {"Retry-After": str(seconds)}


def make_request(client, headers=()):
    scope = {"type": "http", "method": "POST", "path": "/login", "headers": list(headers),
             "client": client}
    return Request(scope)


def test_client_ip_is_the_direct_peer():
    assert client_ip(make_request(("203.0.113.7", 5000))) == "203.0.113.7"


def test_client_ip_ignores_a_forged_forwarded_header():
    request = make_request(("203.0.113.7", 5000), [(b"x-forwarded-for", b"198.51.100.1")])
    assert client_ip(request) == "203.0.113.7"


def test_client_ip_without_a_client():
    assert client_ip(make_request(None)) == "unknown"


def test_login_failures_for_one_account_block_only_that_account():
    request = make_request(("203.0.113.7", 5000))
    for _ in range(5):
        rate_limit.check_login_allowed(request, "alice@example.com")
        rate_limit.record_login_failure(request, "alice@example.com")

    with pytest.raises(Exception) as blocked:
        rate_limit.check_login_allowed(request, "ALICE@example.com ")  # same account
    assert blocked.value.status_code == 429
    rate_limit.check_login_allowed(request, "bob@example.com")       # not blocked


def test_login_success_clears_the_accounts_failures():
    request = make_request(("203.0.113.7", 5000))
    for _ in range(4):
        rate_limit.record_login_failure(request, "alice@example.com")
    rate_limit.record_login_success(request, "alice@example.com")
    for _ in range(4):
        rate_limit.record_login_failure(request, "alice@example.com")

    rate_limit.check_login_allowed(request, "alice@example.com")       # 4 < 5: allowed


def test_failures_across_many_accounts_block_the_ip():
    request = make_request(("203.0.113.7", 5000))
    for number in range(20):
        rate_limit.record_login_failure(request, f"user{number}@example.com")

    with pytest.raises(Exception) as blocked:
        rate_limit.check_login_allowed(request, "someone-new@example.com")
    assert blocked.value.status_code == 429
    # Another address is not affected.
    rate_limit.check_login_allowed(make_request(("198.51.100.9", 5000)), "someone-new@example.com")
