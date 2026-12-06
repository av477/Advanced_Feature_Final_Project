"""Browser tests for register.html and login.html.

Each test uses its own email address, because the browser tests share one
database for the whole session.
"""

import uuid

import pytest
from playwright.sync_api import Page, expect

pytestmark = pytest.mark.e2e

PASSWORD = "Secret123"


def new_email() -> str:
    return f"user-{uuid.uuid4().hex[:10]}@example.com"


def stored_token(page: Page):
    return page.evaluate("() => localStorage.getItem('access_token')")


def fill_register(page: Page, server_url: str, email: str, password: str, confirm: str | None = None):
    page.goto(f"{server_url}/register")
    page.fill("#email", email)
    page.fill("#password", password)
    page.fill("#confirm-password", password if confirm is None else confirm)


def fill_login(page: Page, server_url: str, email: str, password: str):
    page.goto(f"{server_url}/login")
    page.fill("#email", email)
    page.fill("#password", password)


def register_via_api(page: Page, server_url: str, email: str, password: str = PASSWORD):
    response = page.request.post(f"{server_url}/register", data={"email": email, "password": password})
    assert response.status == 201


def track_requests(page: Page, path: str) -> list[str]:
    """Collect the URL of every request the page sends to ``path``."""
    sent: list[str] = []
    page.on("request", lambda request: sent.append(request.url) if request.url.endswith(path) else None)
    return sent


# ----- Positive ---------------------------------------------------------------


def test_pages_load(page: Page, server_url):
    page.goto(f"{server_url}/register")
    expect(page).to_have_title("Register")
    expect(page.locator("h1")).to_have_text("Create an account")

    page.goto(f"{server_url}/login")
    expect(page).to_have_title("Log in")
    expect(page.locator("h1")).to_have_text("Log in")


def test_register_with_valid_data_shows_success_and_stores_token(page: Page, server_url):
    email = new_email()
    fill_register(page, server_url, email, PASSWORD)

    with page.expect_response(lambda r: r.url.endswith("/register") and r.request.method == "POST") as info:
        page.click("#register-button")

    assert info.value.status == 201
    message = page.locator("#message")
    expect(message).to_have_text(f"Registration successful! You are logged in as {email}.")
    expect(message).to_have_class("status ok")
    assert stored_token(page) == info.value.json()["access_token"]


def test_login_with_correct_credentials_shows_success_and_stores_token(page: Page, server_url):
    email = new_email()
    register_via_api(page, server_url, email)
    fill_login(page, server_url, email, PASSWORD)

    with page.expect_response(lambda r: r.url.endswith("/login") and r.request.method == "POST") as info:
        page.click("#login-button")

    assert info.value.status == 200
    username = email.split("@")[0]
    expect(page.locator("#message")).to_have_text(f"Login successful. Welcome back, {username}!")
    expect(page.locator("#message")).to_have_class("status ok")

    # The stored token is a real JWT the API accepts.
    token = stored_token(page)
    assert token and token.count(".") == 2
    me = page.request.get(f"{server_url}/users/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status == 200
    assert me.json()["email"] == email


# ----- Negative ---------------------------------------------------------------


def test_register_with_short_password_shows_error_without_calling_server(page: Page, server_url):
    sent = track_requests(page, "/register")
    fill_register(page, server_url, new_email(), "Ab1")
    sent.clear()  # ignore the GET that loaded the page

    page.click("#register-button")

    message = page.locator("#message")
    expect(message).to_have_text("Error: Password must be at least 8 characters")
    expect(message).to_have_class("status error")
    expect(page.locator("#password")).to_have_attribute("aria-invalid", "true")
    assert sent == []
    assert stored_token(page) is None


def test_server_rejects_short_password_with_400(page: Page, server_url):
    """The same rule is enforced by the server for clients that skip the page."""
    response = page.request.post(f"{server_url}/register", data={"email": new_email(), "password": "Ab1"})
    assert response.status == 400
    assert response.json()["detail"][0]["loc"] == ["body", "password"]


@pytest.mark.parametrize(
    ("email", "password", "confirm", "error"),
    [
        ("not-an-email", PASSWORD, None, "Error: Please enter a valid email address"),
        (None, "alllowercase1", None,
         "Error: Password must contain an uppercase letter, a lowercase letter and a digit"),
        (None, PASSWORD, "Secret124", "Error: Passwords do not match"),
    ],
)
def test_register_client_side_checks(page: Page, server_url, email, password, confirm, error):
    fill_register(page, server_url, email or new_email(), password, confirm)
    page.click("#register-button")
    expect(page.locator("#message")).to_have_text(error)


def test_register_existing_email_shows_server_error(page: Page, server_url):
    email = new_email()
    register_via_api(page, server_url, email)
    fill_register(page, server_url, email, PASSWORD)

    with page.expect_response(lambda r: r.url.endswith("/register") and r.request.method == "POST") as info:
        page.click("#register-button")

    assert info.value.status == 409
    expect(page.locator("#message")).to_have_text("Error: Username or email already registered")
    expect(page.locator("#message")).to_have_class("status error")


def test_login_with_wrong_password_shows_invalid_credentials(page: Page, server_url):
    email = new_email()
    register_via_api(page, server_url, email)
    fill_login(page, server_url, email, "Wrong1234")

    with page.expect_response(lambda r: r.url.endswith("/login") and r.request.method == "POST") as info:
        page.click("#login-button")

    assert info.value.status == 401
    message = page.locator("#message")
    expect(message).to_have_text("Error: Invalid email or password")
    expect(message).to_have_class("status error")
    assert stored_token(page) is None


def test_login_unknown_email_shows_same_message(page: Page, server_url):
    fill_login(page, server_url, new_email(), PASSWORD)
    page.click("#login-button")
    expect(page.locator("#message")).to_have_text("Error: Invalid email or password")


def test_login_with_empty_fields_shows_error(page: Page, server_url):
    sent = track_requests(page, "/login")
    fill_login(page, server_url, "", "")
    sent.clear()

    page.click("#login-button")

    expect(page.locator("#message")).to_have_text("Error: Please enter a valid email address")
    assert sent == []


# ----- Using the stored token for authenticated requests -------------------------


def login_in_browser(page: Page, server_url: str, email: str, password: str = PASSWORD):
    fill_login(page, server_url, email, password)
    page.click("#login-button")
    expect(page.locator("#message")).to_have_class("status ok")


def test_login_sends_token_to_users_me_and_shows_account(page: Page, server_url):
    email = new_email()
    register_via_api(page, server_url, email)
    fill_login(page, server_url, email, PASSWORD)

    with page.expect_request(lambda r: r.url.endswith("/users/me")) as info:
        page.click("#login-button")

    # The page itself made the authenticated request with the stored JWT.
    assert info.value.headers["authorization"] == f"Bearer {stored_token(page)}"
    expect(page.locator("#account")).to_be_visible()
    expect(page.locator("#account-name")).to_have_text(
        f"Logged in as {email.split('@')[0]} ({email})"
    )


def test_register_shows_account_bar(page: Page, server_url):
    email = new_email()
    fill_register(page, server_url, email, PASSWORD)
    page.click("#register-button")

    expect(page.locator("#account-name")).to_contain_text(f"({email})")


@pytest.mark.parametrize("path", ["/", "/register", "/login"])
def test_logged_in_state_survives_reload_and_navigation(page: Page, server_url, path):
    email = new_email()
    register_via_api(page, server_url, email)
    login_in_browser(page, server_url, email)

    page.goto(f"{server_url}{path}")

    expect(page.locator("#account-name")).to_contain_text(f"({email})")


def test_logout_clears_token_and_hides_account(page: Page, server_url):
    email = new_email()
    register_via_api(page, server_url, email)
    login_in_browser(page, server_url, email)

    page.click("#logout-button")

    expect(page.locator("#account")).to_be_hidden()
    assert stored_token(page) is None
    page.reload()
    expect(page.locator("#account")).to_be_hidden()


def test_invalid_stored_token_is_rejected_and_cleared(page: Page, server_url):
    page.goto(f"{server_url}/login")
    page.evaluate("() => localStorage.setItem('access_token', 'not-a-real-jwt')")

    with page.expect_response(lambda r: r.url.endswith("/users/me")) as info:
        page.reload()

    assert info.value.status == 401
    expect(page.locator("#account")).to_be_hidden()
    page.wait_for_function("() => localStorage.getItem('access_token') === null")


def test_no_token_means_no_account_request(page: Page, server_url):
    sent = track_requests(page, "/users/me")
    page.goto(f"{server_url}/login")

    expect(page.locator("#account")).to_be_hidden()
    assert sent == []


def test_failed_login_hides_previous_account(page: Page, server_url):
    email = new_email()
    register_via_api(page, server_url, email)
    login_in_browser(page, server_url, email)

    page.fill("#password", "Wrong1234")
    page.click("#login-button")

    expect(page.locator("#message")).to_have_text("Error: Invalid email or password")
    expect(page.locator("#account")).to_be_hidden()
    assert stored_token(page) is None
