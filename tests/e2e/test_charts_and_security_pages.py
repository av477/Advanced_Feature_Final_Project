"""Browser tests for the optimizations beyond the requirements:

* the charts on My calculations (per operation, per day);
* rate limiting, as the login and profile pages show it;
* the Content-Security-Policy: the pages still work, injected scripts don't.

Each test registers its own user, because the browser tests share one database.
"""

import re
from urllib.parse import parse_qs, urlparse

import pytest
from playwright.sync_api import Browser, Page, expect

from tests.e2e.test_calculations_page import (
    add_in_browser,
    api_create,
    expect_message,
    new_user,
    open_page_as,
)
from tests.e2e.test_profile_and_stats_pages import (
    PASSWORD,
    fill_password_form,
    log_in_in_browser,
    open_profile,
    register,
)

pytestmark = pytest.mark.e2e


def type_bar(page: Page, operation: str):
    return page.locator(f'#chart-by-type rect.bar[data-type="{operation}"]')


def day_bars(page: Page):
    return page.locator("#chart-daily rect.bar")


def wait_for_stats(page: Page) -> None:
    expect(page.locator("#stats")).to_have_attribute("data-loaded", "true")


def daily_requests(page: Page) -> list[dict]:
    """Record the query parameters of every chart-data request."""
    sent: list[dict] = []

    def record(request):
        url = urlparse(request.url)
        if url.path == "/calculations/stats/daily":
            sent.append({key: values[0] for key, values in parse_qs(url.query).items()})

    page.on("request", record)
    return sent


# ----- Charts: positive -----------------------------------------------------------


def test_new_user_sees_empty_charts(page: Page, server_url):
    open_page_as(page, server_url, new_user(page, server_url))
    wait_for_stats(page)

    expect(page.locator("#chart-by-type rect.bar")).to_have_count(6)
    for operation in ("Add", "Sub", "Multiply", "Divide", "Power", "Modulus"):
        expect(type_bar(page, operation)).to_have_attribute("data-count", "0")
    expect(day_bars(page)).to_have_count(30)
    expect(page.locator("#chart-daily-note")).to_have_text("No calculations in the last 30 days.")


def test_charts_show_existing_calculations(page: Page, server_url):
    user = new_user(page, server_url)
    api_create(page, server_url, user, 2, 3, "Add")
    api_create(page, server_url, user, 4, 2, "Power")
    api_create(page, server_url, user, 3, 1, "Add")
    open_page_as(page, server_url, user)
    wait_for_stats(page)

    expect(type_bar(page, "Add")).to_have_attribute("data-count", "2")
    expect(type_bar(page, "Power")).to_have_attribute("data-count", "1")
    expect(type_bar(page, "Sub")).to_have_attribute("data-count", "0")
    # The longest bar is the most used operation; unused ones have no bar.
    add_width = float(type_bar(page, "Add").get_attribute("width"))
    power_width = float(type_bar(page, "Power").get_attribute("width"))
    assert add_width == pytest.approx(2 * power_width)
    assert float(type_bar(page, "Sub").get_attribute("width")) == 0
    # All three were made today: the last (rightmost) day.
    expect(day_bars(page).last).to_have_attribute("data-count", "3")
    expect(page.locator("#chart-daily-note")).to_contain_text("3 calculations in the last 30 days")


def test_bars_have_tooltips(page: Page, server_url):
    user = new_user(page, server_url)
    api_create(page, server_url, user, 2, 3, "Add")
    api_create(page, server_url, user, 2, 3, "Add")
    open_page_as(page, server_url, user)
    wait_for_stats(page)

    expect(type_bar(page, "Add").locator("title")).to_have_text("Add: 2 calculations (100%)")
    expect(day_bars(page).last.locator("title")).to_contain_text(": 2 calculations")
    expect(page.locator("#chart-by-type")).to_have_attribute(
        "aria-label", re.compile(r"^Calculations per operation: Add 2, Sub 0")
    )


def test_charts_update_after_add_and_delete(page: Page, server_url):
    user = new_user(page, server_url)
    calc = api_create(page, server_url, user, 1, 1, "Sub")
    open_page_as(page, server_url, user)
    wait_for_stats(page)
    expect(day_bars(page).last).to_have_attribute("data-count", "1")

    add_in_browser(page, "6", "3", "Divide")
    expect(type_bar(page, "Divide")).to_have_attribute("data-count", "1")
    expect(day_bars(page).last).to_have_attribute("data-count", "2")

    page.once("dialog", lambda dialog: dialog.accept())
    page.locator(f'#calc-table tbody tr[data-id="{calc["id"]}"] .delete-button').click()
    expect(type_bar(page, "Sub")).to_have_attribute("data-count", "0")
    expect(day_bars(page).last).to_have_attribute("data-count", "1")


@pytest.mark.parametrize(("days", "label"), [("7", "Last 7 days"), ("90", "Last 90 days")])
def test_period_can_be_changed(page: Page, server_url, days, label):
    user = new_user(page, server_url)
    api_create(page, server_url, user, 1, 2, "Add")
    open_page_as(page, server_url, user)
    wait_for_stats(page)
    sent = daily_requests(page)

    page.select_option("#chart-days", label=label)

    expect(day_bars(page)).to_have_count(int(days))
    expect(day_bars(page).last).to_have_attribute("data-count", "1")
    expect(page.locator("#chart-daily-note")).to_contain_text(f"in the last {days} days")
    assert sent and sent[-1]["days"] == days


def test_days_follow_the_browsers_time_zone(browser: Browser, server_url):
    context = browser.new_context(timezone_id="Asia/Tokyo")
    page = context.new_page()
    try:
        sent = daily_requests(page)
        open_page_as(page, server_url, new_user(page, server_url))
        wait_for_stats(page)

        assert sent[0]["tz"] == "Asia/Tokyo"
        expect(page.locator("#chart-daily-title")).to_have_text("Per day (Asia/Tokyo)")
    finally:
        context.close()


# ----- Charts: negative -----------------------------------------------------------


def test_unknown_time_zone_falls_back_to_utc(browser: Browser, server_url):
    context = browser.new_context(timezone_id="Asia/Tokyo")
    page = context.new_page()
    try:
        # Pretend the server doesn't know the browser's zone.
        page.route(
            re.compile(r".*/calculations/stats/daily\?.*tz=Asia%2FTokyo.*"),
            lambda route: route.fulfill(
                status=422, content_type="application/json",
                body='{"detail": [{"msg": "Value error, unknown time zone"}]}',
            ),
        )
        open_page_as(page, server_url, new_user(page, server_url))
        wait_for_stats(page)

        expect(page.locator("#chart-daily-title")).to_have_text("Per day (UTC)")
        expect(day_bars(page)).to_have_count(30)
        expect(page.locator("#message")).to_have_text("")
    finally:
        context.close()


def test_chart_data_error_is_shown(page: Page, server_url):
    user = new_user(page, server_url)
    page.route(
        "**/calculations/stats/daily?**",
        lambda route: route.fulfill(
            status=500, content_type="application/json", body='{"detail": "Database unavailable"}'
        ),
    )
    open_page_as(page, server_url, user)

    expect_message(page, "Error: Database unavailable", "error")
    expect(page.locator("#stats")).not_to_have_attribute("data-loaded", "true")


def test_charts_are_hidden_when_logged_out(page: Page, server_url):
    open_page_as(page, server_url, None)

    expect(page.locator("#login-required")).to_be_visible()
    expect(page.locator("#chart-daily")).to_be_hidden()
    expect(page.locator("#chart-by-type")).to_be_hidden()


# ----- Rate limiting --------------------------------------------------------------


def test_login_page_shows_the_rate_limit(page: Page, server_url):
    user = register(page, server_url)
    for _ in range(5):
        log_in_in_browser(page, server_url, user["email"], "Wrong-pass1")
        expect_message(page, "Error: Invalid email or password", "error")

    # Even the right password is refused until the 5 minutes have passed.
    log_in_in_browser(page, server_url, user["email"], PASSWORD)
    expect_message(
        page, "Error: Too many failed login attempts. Please try again in 5 minutes.", "error"
    )
    assert page.evaluate("() => localStorage.getItem('access_token')") is None


def test_rate_limit_does_not_affect_other_accounts(page: Page, server_url):
    blocked, other = register(page, server_url), register(page, server_url)
    for _ in range(5):
        log_in_in_browser(page, server_url, blocked["email"], "Wrong-pass1")
        expect_message(page, "Error: Invalid email or password", "error")

    log_in_in_browser(page, server_url, other["email"], PASSWORD)
    expect_message(page, f"Login successful. Welcome back, {other['username']}!", "ok")


def test_profile_page_shows_the_password_change_limit(page: Page, server_url):
    user = register(page, server_url)
    open_profile(page, server_url, user)
    for _ in range(5):
        fill_password_form(page, "Wrong-pass1", "Better456")
        page.click("#change-password-button")
        expect(page.locator("#message")).to_contain_text("incorrect")

    fill_password_form(page, PASSWORD, "Better456")
    page.click("#change-password-button")

    expect_message(
        page, "Error: Too many wrong current passwords. Please try again in 5 minutes.", "error"
    )
    # Still logged in with the old password: nothing changed.
    login = page.request.post(f"{server_url}/login", data={"email": user["email"], "password": PASSWORD})
    assert login.status == 200


# ----- Content-Security-Policy ----------------------------------------------------


def csp_errors(page: Page) -> list[str]:
    errors: list[str] = []
    page.on(
        "console",
        lambda message: errors.append(message.text)
        if "Content Security Policy" in message.text else None,
    )
    return errors


@pytest.mark.parametrize("path", ["/", "/login", "/register", "/my-calculations", "/profile"])
def test_pages_work_under_the_csp(page: Page, server_url, path):
    errors = csp_errors(page)
    user = new_user(page, server_url)
    page.goto(f"{server_url}/login")
    page.evaluate("(t) => localStorage.setItem('access_token', t)", user["token"])

    page.goto(f"{server_url}{path}")
    # The shared script in base.html ran: it filled in the "Logged in as" bar.
    expect(page.locator("#account-name")).to_contain_text(user["email"])
    if path == "/my-calculations":
        wait_for_stats(page)

    assert errors == []


def test_injected_script_is_blocked(page: Page, server_url):
    errors = csp_errors(page)
    page.goto(server_url)

    # What an XSS attack would do: add a script the server didn't send.
    page.evaluate("""() => {
        const script = document.createElement("script");
        script.textContent = "window.hacked = true";
        document.body.appendChild(script);
    }""")

    assert page.evaluate("() => window.hacked") is None
    page.wait_for_timeout(200)  # console messages arrive asynchronously
    assert any("script-src" in error for error in errors)


def test_page_cannot_be_framed(page: Page, server_url):
    page.set_content(f'<iframe id="victim" src="{server_url}/login"></iframe>')
    page.wait_for_timeout(1000)

    frame = page.frame_locator("#victim")
    expect(frame.locator("#login-form")).to_have_count(0)
