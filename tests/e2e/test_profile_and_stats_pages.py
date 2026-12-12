"""Browser tests for the two newest features:

* the Profile page (/profile): update username/email, change password
* the Summary panel on My calculations (Report/History)

Each test registers its own user, because the browser tests share one database.
"""

import uuid
from urllib.parse import urlparse

import pytest
from playwright.sync_api import Page, expect

from tests.e2e.test_calculations_page import (
    add_in_browser,
    api_create,
    expect_message,
    new_user,
    open_page_as,
    row_for,
)

pytestmark = pytest.mark.e2e

PASSWORD = "Secret123"
NEW_PASSWORD = "Better456"


# ----- Helpers ---------------------------------------------------------------------


def register(page: Page, server_url: str) -> dict:
    """Register with a known username; returns {"username", "email", "token", "headers"}."""
    name = f"prof-{uuid.uuid4().hex[:10]}"
    email = f"{name}@example.com"
    response = page.request.post(
        f"{server_url}/register", data={"username": name, "email": email, "password": PASSWORD}
    )
    assert response.status == 201
    token = response.json()["access_token"]
    return {"username": name, "email": email, "token": token,
            "headers": {"Authorization": f"Bearer {token}"}}


def log_in_in_browser(page: Page, server_url: str, login: str, password: str) -> None:
    page.goto(f"{server_url}/login")
    page.fill("#email", login)
    page.fill("#password", password)
    page.click("#login-button")


def open_profile(page: Page, server_url: str, user: dict | None) -> None:
    page.goto(f"{server_url}/login")
    if user is None:
        page.evaluate("() => localStorage.removeItem('access_token')")
    else:
        page.evaluate("(t) => localStorage.setItem('access_token', t)", user["token"])
    page.goto(f"{server_url}/profile")


def track_users_me(page: Page) -> list[str]:
    """Record "METHOD path" for requests that change the profile or password."""
    sent: list[str] = []

    def record(request):
        path = urlparse(request.url).path
        if request.method != "GET" and path.startswith("/users/me"):
            sent.append(f"{request.method} {path}")

    page.on("request", record)
    return sent


def stored_token(page: Page):
    return page.evaluate("() => localStorage.getItem('access_token')")


def fill_password_form(page: Page, current: str, new: str, confirm: str | None = None) -> None:
    page.fill("#current-password", current)
    page.fill("#new-password", new)
    page.fill("#confirm-password", new if confirm is None else confirm)


# ----- Profile page: positive ------------------------------------------------------


def test_nav_links_to_profile(page: Page, server_url):
    page.goto(server_url)
    page.click("nav >> text=Profile")
    expect(page).to_have_url(f"{server_url}/profile")
    expect(page).to_have_title("Profile")
    expect(page.locator("nav a[aria-current=page]")).to_have_text("Profile")


def test_profile_shows_current_details(page: Page, server_url):
    user = register(page, server_url)
    open_profile(page, server_url, user)

    expect(page.locator("#profile-app")).to_be_visible()
    expect(page.locator("#login-required")).to_be_hidden()
    expect(page.locator("#current-username")).to_have_text(user["username"])
    expect(page.locator("#current-email")).to_have_text(user["email"])
    expect(page.locator("#current-created")).not_to_be_empty()
    expect(page.locator("#username")).to_have_value(user["username"])
    expect(page.locator("#email")).to_have_value(user["email"])


def test_update_username_and_email(page: Page, server_url):
    user = register(page, server_url)
    open_profile(page, server_url, user)
    new_name = f"Renamed-{uuid.uuid4().hex[:8]}"
    new_email = f"{new_name}@Example.com"

    page.fill("#username", new_name)
    page.fill("#email", new_email)
    with page.expect_response(
        lambda r: r.url.endswith("/users/me") and r.request.method == "PATCH"
    ) as info:
        page.click("#save-profile")

    assert info.value.status == 200
    expect_message(page, "Profile updated.", "ok")
    expect(page.locator("#current-username")).to_have_text(new_name.lower())
    expect(page.locator("#current-email")).to_have_text(new_email.lower())
    # The "Logged in as" bar shows the new details too.
    expect(page.locator("#account-name")).to_have_text(
        f"Logged in as {new_name.lower()} ({new_email.lower()})"
    )
    # Saved on the server: a fresh GET /users/me agrees.
    me = page.request.get(f"{server_url}/users/me", headers=user["headers"]).json()
    assert (me["username"], me["email"]) == (new_name.lower(), new_email.lower())


def test_only_changed_fields_are_sent(page: Page, server_url):
    user = register(page, server_url)
    open_profile(page, server_url, user)
    new_email = f"only-{uuid.uuid4().hex[:8]}@example.com"

    page.fill("#email", new_email)
    with page.expect_request(
        lambda r: r.url.endswith("/users/me") and r.method == "PATCH"
    ) as info:
        page.click("#save-profile")

    assert info.value.post_data_json == {"email": new_email}
    expect_message(page, "Profile updated.", "ok")
    expect(page.locator("#current-username")).to_have_text(user["username"])


def test_login_profile_password_change_relogin(page: Page, server_url):
    """The whole flow: log in -> Profile -> change password -> log in again."""
    user = register(page, server_url)   # through the API: the browser has no token yet

    # 1. Log in through the login page.
    log_in_in_browser(page, server_url, user["email"], PASSWORD)
    expect(page.locator("#message")).to_contain_text("Login successful")
    old_token = stored_token(page)
    assert old_token

    # 2. Go to the profile page through the nav.
    page.click("nav >> text=Profile")
    expect(page.locator("#current-email")).to_have_text(user["email"])

    # 3. Change the password.
    fill_password_form(page, PASSWORD, NEW_PASSWORD)
    with page.expect_response(
        lambda r: r.url.endswith("/users/me/password") and r.request.method == "POST"
    ) as info:
        page.click("#change-password-button")

    assert info.value.status == 200
    expect_message(page, "Password changed. Please log in again with your new password.", "ok")
    expect(page.locator("#profile-app")).to_be_hidden()
    expect(page.locator("#relogin")).to_be_visible()
    expect(page.locator("#account")).to_be_hidden()
    page.wait_for_function("() => localStorage.getItem('access_token') === null")

    # The old token no longer works anywhere.
    response = page.request.get(f"{server_url}/users/me",
                                headers={"Authorization": f"Bearer {old_token}"})
    assert response.status == 401
    assert response.json()["detail"] == "Your password was changed. Please log in again."

    # 4. The old password fails, the new one works.
    page.click("#relogin a")
    expect(page).to_have_url(f"{server_url}/login")
    page.fill("#email", user["email"])
    page.fill("#password", PASSWORD)
    page.click("#login-button")
    expect_message(page, "Error: Invalid email or password", "error")

    page.fill("#password", NEW_PASSWORD)
    page.click("#login-button")
    expect(page.locator("#message")).to_contain_text("Login successful")
    expect(page.locator("#account-name")).to_contain_text(user["email"])

    # 5. Back on the profile page with the new token.
    page.goto(f"{server_url}/profile")
    expect(page.locator("#current-username")).to_have_text(user["username"])


# ----- Profile page: negative ------------------------------------------------------


def test_logged_out_user_is_asked_to_log_in(page: Page, server_url):
    sent = track_users_me(page)
    open_profile(page, server_url, None)

    expect(page.locator("#login-required")).to_be_visible()
    expect(page.locator("#login-required")).to_contain_text("You need to be logged in")
    expect(page.locator("#profile-app")).to_be_hidden()
    assert sent == []


def test_taken_username_shows_error(page: Page, server_url):
    other = register(page, server_url)
    user = register(page, server_url)
    open_profile(page, server_url, user)

    page.fill("#username", other["username"])
    page.click("#save-profile")

    expect_message(page, "Error: Username or email already registered", "error")
    expect(page.locator("#username")).to_have_attribute("aria-invalid", "true")
    expect(page.locator("#current-username")).to_have_text(user["username"])


def test_taken_email_shows_error(page: Page, server_url):
    other = register(page, server_url)
    user = register(page, server_url)
    open_profile(page, server_url, user)

    page.fill("#email", other["email"])
    page.click("#save-profile")

    expect_message(page, "Error: Username or email already registered", "error")
    expect(page.locator("#email")).to_have_attribute("aria-invalid", "true")


@pytest.mark.parametrize(
    ("field", "value", "error"),
    [
        ("#username", "ab",
         "Error: Username must be 3-50 characters: letters, digits, dot, dash or underscore"),
        ("#username", "has space",
         "Error: Username must be 3-50 characters: letters, digits, dot, dash or underscore"),
        ("#email", "not-an-email", "Error: Please enter a valid email address"),
    ],
)
def test_bad_profile_input_is_caught_in_the_browser(page: Page, server_url, field, value, error):
    user = register(page, server_url)
    open_profile(page, server_url, user)
    expect(page.locator("#profile-app")).to_be_visible()
    sent = track_users_me(page)

    page.fill(field, value)
    page.click("#save-profile")

    expect_message(page, error, "error")
    expect(page.locator(field)).to_have_attribute("aria-invalid", "true")
    assert sent == []


def test_saving_without_changes_is_caught_in_the_browser(page: Page, server_url):
    user = register(page, server_url)
    open_profile(page, server_url, user)
    expect(page.locator("#profile-app")).to_be_visible()
    sent = track_users_me(page)

    page.click("#save-profile")

    expect_message(page, "Error: Change your username or email before saving", "error")
    assert sent == []


def test_wrong_current_password_shows_error(page: Page, server_url):
    user = register(page, server_url)
    open_profile(page, server_url, user)

    fill_password_form(page, "Wrong1234", NEW_PASSWORD)
    with page.expect_response(lambda r: r.url.endswith("/users/me/password")) as info:
        page.click("#change-password-button")

    assert info.value.status == 400
    expect_message(page, "Error: Current password is incorrect", "error")
    expect(page.locator("#current-password")).to_have_attribute("aria-invalid", "true")
    # Still logged in: nothing changed.
    expect(page.locator("#profile-app")).to_be_visible()
    assert stored_token(page) == user["token"]
    assert page.request.get(f"{server_url}/users/me", headers=user["headers"]).status == 200


@pytest.mark.parametrize(
    ("current", "new", "confirm", "field", "error"),
    [
        ("", NEW_PASSWORD, None, "#current-password", "Error: Please enter your current password"),
        (PASSWORD, "Ab1", None, "#new-password",
         "Error: New password must be at least 8 characters"),
        (PASSWORD, "alllowercase1", None, "#new-password",
         "Error: New password must contain an uppercase letter, a lowercase letter and a digit"),
        (PASSWORD, NEW_PASSWORD, "Different1", "#confirm-password",
         "Error: Passwords do not match"),
        (PASSWORD, PASSWORD, None, "#new-password",
         "Error: New password must be different from the current password"),
    ],
)
def test_bad_password_input_is_caught_in_the_browser(
    page: Page, server_url, current, new, confirm, field, error
):
    user = register(page, server_url)
    open_profile(page, server_url, user)
    expect(page.locator("#profile-app")).to_be_visible()
    sent = track_users_me(page)

    fill_password_form(page, current, new, confirm)
    page.click("#change-password-button")

    expect_message(page, error, "error")
    expect(page.locator(field)).to_have_attribute("aria-invalid", "true")
    assert sent == []


def test_password_changed_elsewhere_logs_this_page_out(page: Page, server_url):
    user = register(page, server_url)
    open_profile(page, server_url, user)
    expect(page.locator("#profile-app")).to_be_visible()

    # Another device changes the password with the same token.
    response = page.request.post(
        f"{server_url}/users/me/password",
        data={"current_password": PASSWORD, "new_password": NEW_PASSWORD},
        headers=user["headers"],
    )
    assert response.status == 200

    page.fill("#username", f"late-{uuid.uuid4().hex[:8]}")
    page.click("#save-profile")

    expect_message(page, "Error: Your session has expired. Please log in again.", "error")
    expect(page.locator("#login-required")).to_be_visible()
    expect(page.locator("#profile-app")).to_be_hidden()
    page.wait_for_function("() => localStorage.getItem('access_token') === null")


def test_log_out_button_hides_the_profile(page: Page, server_url):
    user = register(page, server_url)
    open_profile(page, server_url, user)
    expect(page.locator("#profile-app")).to_be_visible()

    page.click("#logout-button")

    expect(page.locator("#profile-app")).to_be_hidden()
    expect(page.locator("#login-required")).to_be_visible()
    assert stored_token(page) is None


# ----- Summary panel on My calculations (Report/History) ---------------------------


def stat(page: Page, name: str):
    return page.locator(f"#stat-{name}")


def by_type(page: Page, operation: str):
    return page.locator(f'#stat-by-type li[data-type="{operation}"]')


def test_new_user_sees_an_empty_summary(page: Page, server_url):
    open_page_as(page, server_url, new_user(page, server_url))

    expect(page.locator("#stats")).to_have_attribute("data-loaded", "true")
    expect(stat(page, "total")).to_have_text("0")
    for name in ("most-used", "avg-a", "avg-b", "avg-result", "last"):
        expect(stat(page, name)).to_have_text("—")
    expect(page.locator("#stat-by-type li")).to_have_count(6)
    expect(by_type(page, "Add")).to_have_text("Add: 0")
    expect(by_type(page, "Add")).to_have_class("zero")


def test_summary_shows_existing_calculations(page: Page, server_url):
    user = new_user(page, server_url)
    api_create(page, server_url, user, 2, 3, "Add")       # 5
    api_create(page, server_url, user, 4, 2, "Power")     # 16
    api_create(page, server_url, user, 3, 1, "Add")       # 4
    open_page_as(page, server_url, user)

    expect(stat(page, "total")).to_have_text("3")
    expect(stat(page, "most-used")).to_have_text("Add")
    expect(stat(page, "avg-a")).to_have_text("3")
    expect(stat(page, "avg-b")).to_have_text("2")
    expect(stat(page, "avg-result")).to_have_text("8.3333")
    expect(stat(page, "last")).not_to_have_text("—")
    expect(by_type(page, "Add")).to_have_text("Add: 2")
    expect(by_type(page, "Power")).to_have_text("Power: 1")
    expect(by_type(page, "Sub")).to_have_text("Sub: 0")


def test_summary_updates_after_add_edit_and_delete(page: Page, server_url):
    user = new_user(page, server_url)
    open_page_as(page, server_url, user)
    expect(stat(page, "total")).to_have_text("0")

    # Add
    add_in_browser(page, "10", "4", "Sub")                # 6
    expect(stat(page, "total")).to_have_text("1")
    expect(stat(page, "most-used")).to_have_text("Sub")
    expect(stat(page, "avg-result")).to_have_text("6")
    expect(by_type(page, "Sub")).to_have_text("Sub: 1")

    add_in_browser(page, "6", "3", "Multiply")            # 18
    expect(stat(page, "total")).to_have_text("2")
    expect(stat(page, "avg-result")).to_have_text("12")

    # Edit: 6 × 3 -> 6 × 5 = 30
    calc = next(c for c in page.request.get(f"{server_url}/calculations",
                                            headers=user["headers"]).json()
                if c["type"] == "Multiply")
    row_for(page, calc["id"]).locator(".edit-button").click()
    page.fill("#edit-b", "5")
    page.click("#save-button")
    expect(stat(page, "avg-result")).to_have_text("18")   # (6 + 30) / 2
    expect(stat(page, "avg-b")).to_have_text("4.5")
    expect(stat(page, "total")).to_have_text("2")

    # Delete
    page.once("dialog", lambda dialog: dialog.accept())
    row_for(page, calc["id"]).locator(".delete-button").click()
    expect(stat(page, "total")).to_have_text("1")
    expect(by_type(page, "Multiply")).to_have_text("Multiply: 0")
    expect(stat(page, "avg-result")).to_have_text("6")


def test_summary_ignores_other_users_calculations(page: Page, server_url):
    other = new_user(page, server_url)
    for _ in range(3):
        api_create(page, server_url, other, 100, 7, "Modulus")
    user = new_user(page, server_url)
    api_create(page, server_url, user, 1, 1, "Add")
    open_page_as(page, server_url, user)

    expect(stat(page, "total")).to_have_text("1")
    expect(stat(page, "most-used")).to_have_text("Add")
    expect(by_type(page, "Modulus")).to_have_text("Modulus: 0")


def test_summary_is_hidden_when_logged_out(page: Page, server_url):
    open_page_as(page, server_url, None)
    expect(page.locator("#login-required")).to_be_visible()
    expect(page.locator("#stats")).to_be_hidden()
