"""Unit tests for the security headers. Only pages and routes that don't touch
the database are requested, so no database is needed."""

import re

import pytest
from fastapi.testclient import TestClient

from app import security_headers
from app.config import Settings
from app.main import app

pytestmark = pytest.mark.unit

client = TestClient(app)

PAGES = ["/", "/login", "/register", "/my-calculations", "/profile"]


def csp_nonce(response) -> str:
    match = re.search(r"script-src 'self' 'nonce-([^']+)'", response.headers["content-security-policy"])
    assert match, response.headers["content-security-policy"]
    return match.group(1)


@pytest.mark.parametrize("path", PAGES + ["/health"])
def test_every_response_has_the_security_headers(path):
    response = client.get(path)

    assert response.status_code == 200
    for name, value in security_headers.STATIC_HEADERS.items():
        assert response.headers[name] == value
    assert "content-security-policy" in response.headers


def test_csp_is_strict():
    policy = client.get("/").headers["content-security-policy"]
    directives = dict(part.split(" ", 1) for part in policy.split("; "))

    assert directives["default-src"] == "'self'"
    assert directives["object-src"] == "'none'"
    assert directives["frame-ancestors"] == "'none'"
    assert directives["base-uri"] == "'none'"
    # No escape hatches that would let injected code run.
    assert "unsafe-inline" not in policy
    assert "unsafe-eval" not in policy
    assert "*" not in policy


@pytest.mark.parametrize("path", PAGES)
def test_every_script_and_style_on_a_page_carries_this_responses_nonce(path):
    response = client.get(path)
    nonce = csp_nonce(response)

    tags = re.findall(r"<(script|style)\b([^>]*)>", response.text)
    assert tags, "the page should have inline scripts or styles"
    for tag, attributes in tags:
        assert f'nonce="{nonce}"' in attributes, f"<{tag}{attributes}> has no matching nonce"


def test_nonce_is_new_for_every_response():
    nonces = {csp_nonce(client.get("/")) for _ in range(5)}
    assert len(nonces) == 5
    assert all(len(nonce) >= 20 for nonce in nonces)


@pytest.mark.parametrize("path", PAGES)
def test_pages_have_no_inline_event_handlers_or_style_attributes(path):
    """The CSP blocks these, so a page using them would silently break."""
    html = client.get(path).text
    assert not re.search(r"\son[a-z]+\s*=", html)
    assert not re.search(r"\sstyle\s*=", html)
    assert "javascript:" not in html


@pytest.mark.parametrize("path", ["/docs", "/redoc"])
def test_api_docs_have_no_csp_so_they_still_load(path):
    response = client.get(path)

    assert response.status_code == 200
    assert "content-security-policy" not in response.headers
    assert response.headers["x-frame-options"] == "DENY"


@pytest.mark.parametrize("path", ["/login", "/register"])
def test_login_and_register_are_never_cached(path):
    assert client.get(path).headers["cache-control"] == "no-store"


def test_calculator_page_may_be_cached():
    assert "cache-control" not in client.get("/").headers


def test_hsts_is_off_by_default():
    assert "strict-transport-security" not in client.get("/health").headers


def test_hsts_when_turned_on(monkeypatch):
    monkeypatch.setattr(security_headers, "get_settings", lambda: Settings(hsts=True))

    response = client.get("/health")

    assert response.headers["strict-transport-security"] == "max-age=31536000; includeSubDomains"
