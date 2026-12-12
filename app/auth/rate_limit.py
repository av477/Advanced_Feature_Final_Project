"""Rate limiting against password guessing and mass sign-ups.

A ``RateLimiter`` allows at most ``limit`` events per ``window`` seconds for
each key (a sliding window: an event stops counting exactly ``window`` seconds
after it happened). The app uses four of them:

* failed logins per (client IP, account): stops guessing one account's password;
* failed logins per client IP: stops trying one password on many accounts;
* wrong *current* passwords per user on the password-change form;
* new accounts per client IP.

Only **failures** count for logins and password changes, so a user who types
their password correctly is never slowed down, and a successful login clears
that account's failures.

The counters live in this process's memory. That is enough for this app,
which runs as one uvicorn process; several processes or servers would need a
shared store such as Redis.
"""

import math
import threading
import time
from collections import deque
from collections.abc import Callable

from fastapi import HTTPException, Request, status

from app.config import get_settings


class RateLimiter:
    """At most ``limit`` events per ``window`` seconds for each key."""

    # Above this many keys, forget the ones whose events have all expired.
    _PRUNE_THRESHOLD = 10_000

    def __init__(self, limit: int, window: float, clock: Callable[[], float] = time.monotonic):
        if limit < 1 or window <= 0:
            raise ValueError("limit must be at least 1 and window must be positive")
        self.limit = limit
        self.window = window
        self._clock = clock
        self._events: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def _recent(self, key: str, now: float) -> deque[float]:
        """The key's events still inside the window (older ones are dropped)."""
        events = self._events.get(key)
        if events is None:
            return deque()
        while events and events[0] <= now - self.window:
            events.popleft()
        if not events:
            del self._events[key]
        return events

    def retry_after(self, key: str) -> int:
        """0 if another event is allowed now, otherwise the whole seconds to wait."""
        with self._lock:
            now = self._clock()
            events = self._recent(key, now)
            if len(events) < self.limit:
                return 0
            # The oldest event leaves the window first and frees a slot.
            return max(1, math.ceil(events[0] + self.window - now))

    def hit(self, key: str) -> None:
        """Record one event for ``key``."""
        with self._lock:
            now = self._clock()
            if len(self._events) > self._PRUNE_THRESHOLD:
                for stale in list(self._events):
                    self._recent(stale, now)
            self._events.setdefault(key, deque()).append(now)

    def reset(self, key: str | None = None) -> None:
        """Forget ``key``'s events, or every key's if ``key`` is None."""
        with self._lock:
            if key is None:
                self._events.clear()
            else:
                self._events.pop(key, None)


def _make_limiters() -> dict[str, RateLimiter]:
    settings = get_settings()
    window = settings.login_failure_window_seconds
    return {
        "login_account": RateLimiter(settings.login_max_failures, window),
        "login_ip": RateLimiter(settings.login_max_failures_per_ip, window),
        "password_change": RateLimiter(settings.login_max_failures, window),
        "register": RateLimiter(settings.register_max_per_ip, settings.register_window_seconds),
    }


limiters = _make_limiters()


def reset_all() -> None:
    """Clear every counter (the tests call this between tests)."""
    for limiter in limiters.values():
        limiter.reset()


def client_ip(request: Request) -> str:
    """The address the request came from.

    It is the direct peer, not an ``X-Forwarded-For`` header: clients can
    write any value into that header, so trusting it would let an attacker
    pick a fresh "IP" for every guess.
    """
    return request.client.host if request.client else "unknown"


def too_many_requests(seconds: int, what: str) -> HTTPException:
    """429 with a ``Retry-After`` header and a message the pages can show."""
    minutes = math.ceil(seconds / 60)
    wait = f"{seconds} seconds" if seconds < 60 else f"{minutes} minute{'s' if minutes > 1 else ''}"
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail=f"Too many {what}. Please try again in {wait}.",
        headers={"Retry-After": str(seconds)},
    )


# ----- What the routes call ---------------------------------------------------


def _login_keys(request: Request, identifier: str) -> tuple[str, str]:
    ip = client_ip(request)
    return f"{ip}|{identifier.strip().lower()}", ip


def check_login_allowed(request: Request, identifier: str) -> None:
    """Raise 429 if this IP has failed too often, for this account or overall."""
    account_key, ip_key = _login_keys(request, identifier)
    wait = max(
        limiters["login_account"].retry_after(account_key),
        limiters["login_ip"].retry_after(ip_key),
    )
    if wait:
        raise too_many_requests(wait, "failed login attempts")


def record_login_failure(request: Request, identifier: str) -> None:
    account_key, ip_key = _login_keys(request, identifier)
    limiters["login_account"].hit(account_key)
    limiters["login_ip"].hit(ip_key)


def record_login_success(request: Request, identifier: str) -> None:
    """A correct password clears this account's failures (not the IP's total)."""
    account_key, _ = _login_keys(request, identifier)
    limiters["login_account"].reset(account_key)


def check_password_change_allowed(user_id: object) -> None:
    wait = limiters["password_change"].retry_after(str(user_id))
    if wait:
        raise too_many_requests(wait, "wrong current passwords")


def record_password_change_failure(user_id: object) -> None:
    limiters["password_change"].hit(str(user_id))


def check_and_record_registration(request: Request) -> None:
    """Count one sign-up attempt for this IP, or raise 429 if it has made too many."""
    ip = client_ip(request)
    wait = limiters["register"].retry_after(ip)
    if wait:
        raise too_many_requests(wait, "new accounts from this address")
    limiters["register"].hit(ip)
