"""Browser tests for the new Power and Modulus calculation types.

Covers the Calculator page and the My calculations page (Add, Browse, Read,
Edit), client-side checks that stop a request, and server error messages.
"""

import pytest
from playwright.sync_api import Page, expect

from tests.e2e.test_calculations_page import (
    add_in_browser,
    api_create,
    api_list,
    expect_message,
    new_user,
    open_page_as,
    row_for,
    rows,
    track_api,
)

pytestmark = pytest.mark.e2e


def calculate(page: Page, server_url: str, a: str, b: str, operation: str) -> None:
    page.goto(server_url)
    page.fill("#a", a)
    page.fill("#b", b)
    page.select_option("#type", operation)
    page.click("#calculate")


# ----- Calculator page ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("a", "b", "operation", "expected"),
    [
        ("2", "10", "Power", "Result: 1024"),
        ("9", "0.5", "Power", "Result: 3"),
        ("2", "-2", "Power", "Result: 0.25"),
        ("17", "5", "Modulus", "Result: 2"),
        ("-7", "3", "Modulus", "Result: 2"),
    ],
)
def test_calculator_new_types(page: Page, server_url, a, b, operation, expected):
    calculate(page, server_url, a, b, operation)
    expect(page.locator("#result")).to_have_text(expected)
    expect(page.locator("#result")).to_have_class("ok")


@pytest.mark.parametrize(
    ("a", "b", "operation", "error"),
    [
        ("5", "0", "Modulus", "Error: b must not be zero for Modulus"),
        ("0", "-1", "Power", "Error: Cannot raise 0 to a negative power"),
        ("-8", "0.5", "Power",
         "Error: A negative number can only be raised to a whole-number power"),
        ("10", "400", "Power", "Error: Result is too large to store"),
    ],
)
def test_calculator_new_type_errors(page: Page, server_url, a, b, operation, error):
    calculate(page, server_url, a, b, operation)
    expect(page.locator("#result")).to_have_text(error)
    expect(page.locator("#result")).to_have_class("error")


# ----- My calculations: positive -----------------------------------------------------


def test_operation_list_includes_new_types(page: Page, server_url):
    open_page_as(page, server_url, new_user(page, server_url))
    expect(page.locator("#add-type option")).to_have_text(
        [
            "Add (a + b)",
            "Sub (a − b)",
            "Multiply (a × b)",
            "Divide (a ÷ b)",
            "Power (a ^ b)",
            "Modulus (a mod b)",
        ]
    )


@pytest.mark.parametrize(
    ("a", "b", "operation", "expression", "result"),
    [
        ("2", "10", "Power", "2 ^ 10", "1024"),
        ("4", "-1", "Power", "4 ^ -1", "0.25"),
        ("17", "5", "Modulus", "17 mod 5", "2"),
        ("5.5", "2", "Modulus", "5.5 mod 2", "1.5"),
    ],
)
def test_add_new_types(page: Page, server_url, a, b, operation, expression, result):
    user = new_user(page, server_url)
    open_page_as(page, server_url, user)

    with page.expect_response(
        lambda r: r.url.endswith("/calculations") and r.request.method == "POST"
    ) as info:
        add_in_browser(page, a, b, operation)

    assert info.value.status == 201
    expect_message(page, f"Calculation added: {expression} = {result}", "ok")
    expect(rows(page).locator(".expression")).to_have_text(expression)
    expect(rows(page).locator(".result")).to_have_text(result)
    stored = api_list(page, server_url, user)
    assert [(c["type"], c["result"]) for c in stored] == [(operation, float(result))]


def test_view_power_details(page: Page, server_url):
    user = new_user(page, server_url)
    calc = api_create(page, server_url, user, 3, 4, "Power")
    open_page_as(page, server_url, user)

    row_for(page, calc["id"]).locator(".view-button").click()

    expect(page.locator("#detail-type")).to_have_text("Power")
    expect(page.locator("#detail-result")).to_have_text("81")


def test_edit_power_recomputes(page: Page, server_url):
    user = new_user(page, server_url)
    calc = api_create(page, server_url, user, 2, 3, "Power")
    open_page_as(page, server_url, user)

    row_for(page, calc["id"]).locator(".edit-button").click()
    expect(page.locator("#edit-type")).to_have_text("Power")
    page.fill("#edit-b", "8")
    page.click("#save-button")

    expect_message(page, "Calculation updated: 2 ^ 8 = 256", "ok")
    expect(row_for(page, calc["id"]).locator(".result")).to_have_text("256")
    assert api_list(page, server_url, user)[0]["result"] == 256


def test_edit_modulus_recomputes(page: Page, server_url):
    user = new_user(page, server_url)
    calc = api_create(page, server_url, user, 17, 5, "Modulus")
    open_page_as(page, server_url, user)

    row_for(page, calc["id"]).locator(".edit-button").click()
    page.fill("#edit-a", "23")
    page.click("#save-button")

    expect_message(page, "Calculation updated: 23 mod 5 = 3", "ok")


def test_delete_modulus(page: Page, server_url):
    user = new_user(page, server_url)
    calc = api_create(page, server_url, user, 9, 4, "Modulus")
    open_page_as(page, server_url, user)

    page.once("dialog", lambda dialog: dialog.accept())
    row_for(page, calc["id"]).locator(".delete-button").click()

    expect_message(page, "Calculation deleted: 9 mod 4 = 1", "ok")
    assert api_list(page, server_url, user) == []


# ----- My calculations: client-side checks (nothing is sent) -------------------------


@pytest.mark.parametrize(
    ("a", "b", "operation", "error"),
    [
        ("5", "0", "Modulus", "Error: Cannot take the modulus by zero"),
        ("0", "-1", "Power", "Error: Cannot raise 0 to a negative power"),
        ("-8", "0.5", "Power",
         "Error: A negative number can only be raised to a whole-number power"),
        ("abc", "2", "Power", "Error: a must be a number"),
    ],
)
def test_add_client_side_checks_for_new_types(page: Page, server_url, a, b, operation, error):
    user = new_user(page, server_url)
    open_page_as(page, server_url, user)
    expect(page.locator("#app")).to_be_visible()
    sent = track_api(page)

    add_in_browser(page, a, b, operation)

    expect_message(page, error, "error")
    assert not any(s.startswith("POST") for s in sent)
    expect(rows(page)).to_have_count(0)


@pytest.mark.parametrize(
    ("operation", "a", "b", "new_a", "new_b", "error"),
    [
        ("Modulus", 7, 3, "7", "0", "Error: Cannot take the modulus by zero"),
        ("Power", 2, 3, "0", "-2", "Error: Cannot raise 0 to a negative power"),
        ("Power", 2, 3, "-4", "0.5",
         "Error: A negative number can only be raised to a whole-number power"),
    ],
)
def test_edit_client_side_checks_for_new_types(
    page: Page, server_url, operation, a, b, new_a, new_b, error
):
    user = new_user(page, server_url)
    calc = api_create(page, server_url, user, a, b, operation)
    sent = track_api(page)
    open_page_as(page, server_url, user)

    row_for(page, calc["id"]).locator(".edit-button").click()
    page.fill("#edit-a", new_a)
    page.fill("#edit-b", new_b)
    page.click("#save-button")

    expect_message(page, error, "error")
    assert not any(s.startswith("PATCH") for s in sent)


# ----- My calculations: server error ---------------------------------------------------


def test_power_too_large_shows_server_error(page: Page, server_url):
    user = new_user(page, server_url)
    open_page_as(page, server_url, user)

    with page.expect_response(lambda r: r.request.method == "POST") as info:
        add_in_browser(page, "10", "400", "Power")

    assert info.value.status == 422
    expect_message(page, "Error: Result is too large to store", "error")
    expect(rows(page)).to_have_count(0)
