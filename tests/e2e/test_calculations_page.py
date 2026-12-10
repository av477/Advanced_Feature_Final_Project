"""Browser tests for the My calculations page (/my-calculations).

The page drives the BREAD API: Browse (table), Read (View), Edit (form),
Add (form) and Delete (button + confirm dialog). Each test registers its own
user, because the browser tests share one database for the whole session.
"""

import re
import uuid
from urllib.parse import urlparse

import pytest
from playwright.sync_api import Page, expect

pytestmark = pytest.mark.e2e

PASSWORD = "Secret123"


# ----- Helpers ---------------------------------------------------------------------


def new_user(page: Page, server_url: str) -> dict:
    """Register through the API; returns {"email", "token", "headers"}."""
    email = f"bread-{uuid.uuid4().hex[:10]}@example.com"
    response = page.request.post(
        f"{server_url}/register", data={"email": email, "password": PASSWORD}
    )
    assert response.status == 201
    token = response.json()["access_token"]
    return {"email": email, "token": token, "headers": {"Authorization": f"Bearer {token}"}}


def open_page_as(page: Page, server_url: str, user: dict | None) -> None:
    """Open My calculations, logged in as ``user`` (or logged out for None)."""
    page.goto(f"{server_url}/login")
    if user is None:
        page.evaluate("() => localStorage.removeItem('access_token')")
    else:
        page.evaluate("(t) => localStorage.setItem('access_token', t)", user["token"])
    page.goto(f"{server_url}/my-calculations")


def api_create(page: Page, server_url: str, user: dict, a, b, operation) -> dict:
    response = page.request.post(
        f"{server_url}/calculations",
        data={"a": a, "b": b, "type": operation},
        headers=user["headers"],
    )
    assert response.status == 201
    return response.json()


def api_list(page: Page, server_url: str, user: dict) -> list[dict]:
    response = page.request.get(f"{server_url}/calculations", headers=user["headers"])
    assert response.status == 200
    return response.json()


def rows(page: Page):
    return page.locator("#calc-table tbody tr")


def row_for(page: Page, calc_id: str):
    return page.locator(f'#calc-table tbody tr[data-id="{calc_id}"]')


def add_in_browser(page: Page, a: str, b: str, operation: str) -> None:
    page.fill("#add-a", a)
    page.fill("#add-b", b)
    page.select_option("#add-type", operation)
    page.click("#add-button")


def track_api(page: Page) -> list[str]:
    """Record "METHOD path" for every request the page sends to /calculations."""
    sent: list[str] = []

    def record(request):
        path = urlparse(request.url).path
        if path.startswith("/calculations"):
            sent.append(f"{request.method} {path}")

    page.on("request", record)
    return sent


def expect_message(page: Page, text: str, kind: str) -> None:
    message = page.locator("#message")
    expect(message).to_have_text(text)
    expect(message).to_have_class(f"status {kind}")


# ----- Positive: the page and each BREAD operation ---------------------------------


def test_nav_links_to_my_calculations(page: Page, server_url):
    page.goto(server_url)
    page.click("nav >> text=My calculations")
    expect(page).to_have_url(f"{server_url}/my-calculations")
    expect(page).to_have_title("My calculations")
    expect(page.locator("nav a[aria-current=page]")).to_have_text("My calculations")


def test_new_user_sees_forms_and_empty_list(page: Page, server_url):
    user = new_user(page, server_url)
    open_page_as(page, server_url, user)

    expect(page.locator("#app")).to_be_visible()
    expect(page.locator("#login-required")).to_be_hidden()
    expect(page.locator("#empty")).to_have_text("No calculations yet. Add one above.")
    expect(rows(page)).to_have_count(0)
    expect(page.locator("#account-name")).to_contain_text(user["email"])


@pytest.mark.parametrize(
    ("a", "b", "operation", "expression", "result"),
    [
        ("10", "5", "Add", "10 + 5", "15"),
        ("10", "5", "Sub", "10 − 5", "5"),
        ("10", "5", "Multiply", "10 × 5", "50"),
        ("10", "4", "Divide", "10 ÷ 4", "2.5"),
        ("-3", "1.5", "Add", "-3 + 1.5", "-1.5"),
    ],
)
def test_add_creates_calculation(page: Page, server_url, a, b, operation, expression, result):
    user = new_user(page, server_url)
    open_page_as(page, server_url, user)

    with page.expect_response(
        lambda r: r.url.endswith("/calculations") and r.request.method == "POST"
    ) as info:
        add_in_browser(page, a, b, operation)

    assert info.value.status == 201
    expect_message(page, f"Calculation added: {expression} = {result}", "ok")
    expect(rows(page)).to_have_count(1)
    expect(rows(page).locator(".expression")).to_have_text(expression)
    expect(rows(page).locator(".result")).to_have_text(result)
    expect(page.locator("#empty")).to_be_hidden()
    # The form is cleared for the next one.
    expect(page.locator("#add-a")).to_have_value("")
    # And it really is saved for this user.
    stored = api_list(page, server_url, user)
    assert [(c["type"], c["result"]) for c in stored] == [(operation, float(result))]


def test_browse_lists_only_my_calculations_oldest_first(page: Page, server_url):
    user = new_user(page, server_url)
    other = new_user(page, server_url)
    first = api_create(page, server_url, user, 1, 2, "Add")
    second = api_create(page, server_url, user, 6, 3, "Divide")
    api_create(page, server_url, other, 100, 100, "Multiply")

    open_page_as(page, server_url, user)

    expect(rows(page)).to_have_count(2)
    expect(rows(page).locator(".expression")).to_have_text(["1 + 2", "6 ÷ 3"])
    assert rows(page).nth(0).get_attribute("data-id") == first["id"]
    assert rows(page).nth(1).get_attribute("data-id") == second["id"]
    expect(page.get_by_text("100 × 100")).to_have_count(0)


def test_view_shows_details(page: Page, server_url):
    user = new_user(page, server_url)
    calc = api_create(page, server_url, user, 7, 2, "Sub")
    open_page_as(page, server_url, user)

    with page.expect_response(lambda r: r.url.endswith(f"/calculations/{calc['id']}")) as info:
        row_for(page, calc["id"]).locator(".view-button").click()

    assert info.value.status == 200
    expect(page.locator("#details")).to_be_visible()
    expect(page.locator("#detail-type")).to_have_text("Sub")
    expect(page.locator("#detail-a")).to_have_text("7")
    expect(page.locator("#detail-b")).to_have_text("2")
    expect(page.locator("#detail-result")).to_have_text("5")
    expect(page.locator("#detail-id")).to_have_text(calc["id"])
    expect(page.locator("#detail-created")).not_to_be_empty()

    page.click("#close-details")
    expect(page.locator("#details")).to_be_hidden()


def test_edit_updates_calculation(page: Page, server_url):
    user = new_user(page, server_url)
    calc = api_create(page, server_url, user, 8, 2, "Divide")
    open_page_as(page, server_url, user)

    row_for(page, calc["id"]).locator(".edit-button").click()
    expect(page.locator("#edit-section")).to_be_visible()
    expect(page.locator("#edit-type")).to_have_text("Divide")
    expect(page.locator("#edit-a")).to_have_value("8")
    expect(page.locator("#edit-b")).to_have_value("2")

    page.fill("#edit-a", "20")
    page.fill("#edit-b", "4")
    with page.expect_response(
        lambda r: r.url.endswith(f"/calculations/{calc['id']}") and r.request.method == "PATCH"
    ) as info:
        page.click("#save-button")

    assert info.value.status == 200
    expect_message(page, "Calculation updated: 20 ÷ 4 = 5", "ok")
    expect(page.locator("#edit-section")).to_be_hidden()
    expect(row_for(page, calc["id"]).locator(".expression")).to_have_text("20 ÷ 4")
    expect(row_for(page, calc["id"]).locator(".result")).to_have_text("5")
    stored = api_list(page, server_url, user)
    assert [(c["a"], c["b"], c["result"]) for c in stored] == [(20, 4, 5)]


def test_cancel_edit_changes_nothing(page: Page, server_url):
    user = new_user(page, server_url)
    calc = api_create(page, server_url, user, 8, 2, "Divide")
    sent = track_api(page)
    open_page_as(page, server_url, user)

    row_for(page, calc["id"]).locator(".edit-button").click()
    page.fill("#edit-a", "99")
    page.click("#cancel-edit")

    expect(page.locator("#edit-section")).to_be_hidden()
    assert not any(s.startswith("PATCH") for s in sent)
    assert api_list(page, server_url, user)[0]["a"] == 8


def test_delete_removes_calculation_after_confirm(page: Page, server_url):
    user = new_user(page, server_url)
    keep = api_create(page, server_url, user, 1, 1, "Add")
    gone = api_create(page, server_url, user, 3, 3, "Multiply")
    open_page_as(page, server_url, user)

    dialogs = []
    page.once("dialog", lambda dialog: (dialogs.append(dialog.message), dialog.accept()))
    with page.expect_response(
        lambda r: r.url.endswith(f"/calculations/{gone['id']}") and r.request.method == "DELETE"
    ) as info:
        row_for(page, gone["id"]).locator(".delete-button").click()

    assert info.value.status == 204
    assert dialogs == ["Delete 3 × 3 = 9?"]
    expect_message(page, "Calculation deleted: 3 × 3 = 9", "ok")
    expect(rows(page)).to_have_count(1)
    expect(row_for(page, keep["id"])).to_be_visible()
    response = page.request.get(f"{server_url}/calculations/{gone['id']}", headers=user["headers"])
    assert response.status == 404


def test_dismissed_delete_keeps_calculation(page: Page, server_url):
    user = new_user(page, server_url)
    calc = api_create(page, server_url, user, 1, 1, "Add")
    sent = track_api(page)
    open_page_as(page, server_url, user)

    page.once("dialog", lambda dialog: dialog.dismiss())
    row_for(page, calc["id"]).locator(".delete-button").click()

    expect(rows(page)).to_have_count(1)
    assert not any(s.startswith("DELETE") for s in sent)


def test_full_bread_cycle_in_browser(page: Page, server_url):
    user = new_user(page, server_url)
    open_page_as(page, server_url, user)

    # Add
    add_in_browser(page, "6", "3", "Multiply")
    expect_message(page, "Calculation added: 6 × 3 = 18", "ok")
    # Browse
    expect(rows(page)).to_have_count(1)
    calc_id = rows(page).first.get_attribute("data-id")
    # Read
    row_for(page, calc_id).locator(".view-button").click()
    expect(page.locator("#detail-result")).to_have_text("18")
    # Edit
    row_for(page, calc_id).locator(".edit-button").click()
    page.fill("#edit-a", "10")
    page.fill("#edit-b", "5")
    page.click("#save-button")
    expect_message(page, "Calculation updated: 10 × 5 = 50", "ok")
    # The list survives a reload (it comes from the database).
    page.reload()
    expect(row_for(page, calc_id).locator(".result")).to_have_text("50")
    # Delete
    page.once("dialog", lambda dialog: dialog.accept())
    row_for(page, calc_id).locator(".delete-button").click()
    expect_message(page, "Calculation deleted: 10 × 5 = 50", "ok")
    expect(rows(page)).to_have_count(0)
    expect(page.locator("#empty")).to_be_visible()


# ----- Negative: client-side validation (nothing is sent) --------------------------


@pytest.mark.parametrize(
    ("a", "b", "operation", "error", "bad_field"),
    [
        ("", "5", "Add", "Error: Please enter a value for a", "#add-a"),
        ("5", "  ", "Add", "Error: Please enter a value for b", "#add-b"),
        ("abc", "5", "Add", "Error: a must be a number", "#add-a"),
        ("5", "1,5", "Add", "Error: b must be a number", "#add-b"),
        ("1e999", "5", "Add", "Error: a must be a number", "#add-a"),
        ("10", "0", "Divide", "Error: Cannot divide by zero", "#add-b"),
    ],
)
def test_add_client_side_checks(page: Page, server_url, a, b, operation, error, bad_field):
    user = new_user(page, server_url)
    open_page_as(page, server_url, user)
    expect(page.locator("#app")).to_be_visible()
    sent = track_api(page)

    add_in_browser(page, a, b, operation)

    expect_message(page, error, "error")
    expect(page.locator(bad_field)).to_have_attribute("aria-invalid", "true")
    assert not any(s.startswith("POST") for s in sent)
    expect(rows(page)).to_have_count(0)


def test_add_rejects_an_unknown_operation(page: Page, server_url):
    """Someone edits the page to add an operation the API doesn't support."""
    user = new_user(page, server_url)
    open_page_as(page, server_url, user)
    expect(page.locator("#app")).to_be_visible()
    # Wait for the summary request too, so only new requests are tracked below.
    expect(page.locator("#stats")).to_have_attribute("data-loaded", "true")
    page.evaluate(
        "() => { const s = document.getElementById('add-type');"
        " s.add(new Option('Root', 'Root')); s.value = 'Root'; }"
    )
    sent = track_api(page)

    page.fill("#add-a", "2")
    page.fill("#add-b", "3")
    page.click("#add-button")

    expect_message(page, "Error: Please choose a valid operation", "error")
    assert sent == []


def test_fixing_an_error_clears_it(page: Page, server_url):
    user = new_user(page, server_url)
    open_page_as(page, server_url, user)

    add_in_browser(page, "abc", "1", "Add")
    expect(page.locator("#add-a")).to_have_attribute("aria-invalid", "true")

    add_in_browser(page, "2", "1", "Add")
    expect_message(page, "Calculation added: 2 + 1 = 3", "ok")
    expect(page.locator("#add-a")).not_to_have_attribute("aria-invalid", "true")


@pytest.mark.parametrize(
    ("a", "b", "error"),
    [
        ("", "2", "Error: Please enter a value for a"),
        ("8", "x", "Error: b must be a number"),
        ("8", "0", "Error: Cannot divide by zero"),
        ("8", "2", "Error: Change a or b before saving"),
    ],
)
def test_edit_client_side_checks(page: Page, server_url, a, b, error):
    user = new_user(page, server_url)
    calc = api_create(page, server_url, user, 8, 2, "Divide")
    sent = track_api(page)
    open_page_as(page, server_url, user)

    row_for(page, calc["id"]).locator(".edit-button").click()
    page.fill("#edit-a", a)
    page.fill("#edit-b", b)
    page.click("#save-button")

    expect_message(page, error, "error")
    expect(page.locator("#edit-section")).to_be_visible()
    assert not any(s.startswith("PATCH") for s in sent)


# ----- Negative: error answers from the server -------------------------------------


def test_add_result_too_large_shows_server_error(page: Page, server_url):
    user = new_user(page, server_url)
    open_page_as(page, server_url, user)

    with page.expect_response(
        lambda r: r.url.endswith("/calculations") and r.request.method == "POST"
    ) as info:
        add_in_browser(page, "1e308", "10", "Multiply")

    assert info.value.status == 422
    expect_message(page, "Error: Result is too large to store", "error")
    expect(rows(page)).to_have_count(0)


def test_edit_result_too_large_shows_server_error(page: Page, server_url):
    user = new_user(page, server_url)
    calc = api_create(page, server_url, user, 1e308, 1, "Multiply")
    open_page_as(page, server_url, user)

    row_for(page, calc["id"]).locator(".edit-button").click()
    page.fill("#edit-b", "10")
    with page.expect_response(lambda r: r.request.method == "PATCH") as info:
        page.click("#save-button")

    assert info.value.status == 422
    expect_message(page, "Error: Result is too large to store", "error")
    assert api_list(page, server_url, user)[0]["b"] == 1


@pytest.mark.parametrize("action", ["view", "edit", "delete"])
def test_calculation_deleted_elsewhere_shows_not_found(page: Page, server_url, action):
    user = new_user(page, server_url)
    calc = api_create(page, server_url, user, 4, 2, "Sub")
    open_page_as(page, server_url, user)
    expect(rows(page)).to_have_count(1)

    # Deleted in another tab, after this page loaded its list.
    page.request.delete(f"{server_url}/calculations/{calc['id']}", headers=user["headers"])

    page.once("dialog", lambda dialog: dialog.accept())
    if action == "edit":
        row_for(page, calc["id"]).locator(".edit-button").click()
        page.fill("#edit-a", "5")
        page.click("#save-button")
    else:
        row_for(page, calc["id"]).locator(f".{action}-button").click()

    expect_message(page, "Error: Calculation not found", "error")
    expect(rows(page)).to_have_count(0)  # the list is reloaded


# ----- Negative: not logged in, bad or expired token -------------------------------


def test_logged_out_user_is_asked_to_log_in(page: Page, server_url):
    sent = track_api(page)
    open_page_as(page, server_url, None)

    expect(page.locator("#login-required")).to_be_visible()
    expect(page.locator("#login-required")).to_contain_text("You need to be logged in")
    expect(page.locator("#app")).to_be_hidden()
    assert sent == []


def test_invalid_token_shows_session_expired(page: Page, server_url):
    open_page_as(page, server_url, {"token": "not-a-real-jwt"})

    expect_message(page, "Error: Your session has expired. Please log in again.", "error")
    expect(page.locator("#login-required")).to_be_visible()
    expect(page.locator("#app")).to_be_hidden()
    page.wait_for_function("() => localStorage.getItem('access_token') === null")


def test_token_rejected_during_add_hides_data(page: Page, server_url):
    user = new_user(page, server_url)
    api_create(page, server_url, user, 1, 2, "Add")
    open_page_as(page, server_url, user)
    expect(rows(page)).to_have_count(1)

    # The token stops working (e.g. it expired) while the page is open.
    page.evaluate("() => localStorage.setItem('access_token', 'expired.or.tampered')")
    with page.expect_response(lambda r: r.request.method == "POST") as info:
        add_in_browser(page, "3", "4", "Add")

    assert info.value.status == 401
    expect_message(page, "Error: Your session has expired. Please log in again.", "error")
    expect(page.locator("#app")).to_be_hidden()
    expect(rows(page)).to_have_count(0)
    assert len(api_list(page, server_url, user)) == 1


def test_logout_hides_my_calculations(page: Page, server_url):
    user = new_user(page, server_url)
    api_create(page, server_url, user, 1, 2, "Add")
    open_page_as(page, server_url, user)
    expect(rows(page)).to_have_count(1)

    page.click("#logout-button")

    expect(page.locator("#app")).to_be_hidden()
    expect(page.locator("#login-required")).to_be_visible()
    expect(rows(page)).to_have_count(0)


def test_api_refuses_requests_without_a_token(page: Page, server_url):
    calc_url = f"{server_url}/calculations/{uuid.uuid4()}"
    for response in (
        page.request.get(f"{server_url}/calculations"),
        page.request.post(f"{server_url}/calculations", data={"a": 1, "b": 2, "type": "Add"}),
        page.request.get(calc_url),
        page.request.patch(calc_url, data={"a": 1}),
        page.request.delete(calc_url),
    ):
        assert response.status == 401
        assert response.json() == {"detail": "Not authenticated"}


def test_api_hides_other_users_calculations(page: Page, server_url):
    owner = new_user(page, server_url)
    intruder = new_user(page, server_url)
    calc = api_create(page, server_url, owner, 5, 5, "Add")
    url = f"{server_url}/calculations/{calc['id']}"

    for response in (
        page.request.get(url, headers=intruder["headers"]),
        page.request.patch(url, data={"a": 0}, headers=intruder["headers"]),
        page.request.delete(url, headers=intruder["headers"]),
    ):
        assert response.status == 404
        assert response.json() == {"detail": "Calculation not found"}
    assert api_list(page, server_url, owner) == [calc]


def test_other_users_calculations_never_appear_on_page(page: Page, server_url):
    owner = new_user(page, server_url)
    intruder = new_user(page, server_url)
    api_create(page, server_url, owner, 12, 3, "Divide")

    open_page_as(page, server_url, intruder)

    expect(page.locator("#empty")).to_be_visible()
    expect(rows(page)).to_have_count(0)
    expect(page.get_by_text(re.compile(r"12 ÷ 3"))).to_have_count(0)
