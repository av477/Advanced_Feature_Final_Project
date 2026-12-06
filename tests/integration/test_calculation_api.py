"""HTTP API tests for /calculate and the BREAD routes under /calculations.

Every /calculations route needs a logged-in user (a Bearer token) and only
works on that user's own calculations.
"""

import uuid
from datetime import timedelta

import pytest

from app.auth.tokens import create_access_token

pytestmark = pytest.mark.integration


@pytest.fixture
def owner(make_user):
    return make_user("calc_api")


@pytest.fixture
def other(make_user):
    return make_user("someone_else")


def create(client, user, **payload):
    return client.post(
        "/calculations",
        json={"a": 8, "b": 2, "type": "Divide", **payload},
        headers=user["headers"],
    )


def test_calculator_page(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "<h1>Calculator</h1>" in response.text


# ----- POST /calculate (nothing saved, no login needed) ---------------------------


@pytest.mark.parametrize(
    ("calculation_type", "expected"),
    [("Add", 10), ("Sub", 6), ("Multiply", 16), ("Divide", 4), ("divide", 4)],
)
def test_calculate_without_saving(client, owner, calculation_type, expected):
    response = client.post("/calculate", json={"a": 8, "b": 2, "type": calculation_type})

    assert response.status_code == 200
    assert response.json() == {
        "a": 8,
        "b": 2,
        "type": calculation_type.capitalize(),
        "result": expected,
    }
    assert client.get("/calculations", headers=owner["headers"]).json() == []


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        ({"a": 1, "b": 0, "type": "Divide"}, "b must not be zero"),
        ({"a": 1e308, "b": 10, "type": "Multiply"}, "too large"),
        ({"a": 1, "b": 2, "type": "Power"}, "Input should be"),
    ],
)
def test_calculate_errors_return_422(client, payload, message):
    response = client.post("/calculate", json=payload)
    assert response.status_code == 422
    assert message in response.text


# ----- Login is required ----------------------------------------------------------


ROUTES = [
    ("POST", "/calculations", {"a": 1, "b": 2, "type": "Add"}),
    ("GET", "/calculations", None),
    ("GET", "/calculations/{id}", None),
    ("PATCH", "/calculations/{id}", {"a": 1}),
    ("DELETE", "/calculations/{id}", None),
]


@pytest.mark.parametrize(("method", "path", "body"), ROUTES)
def test_every_route_needs_a_token(client, owner, method, path, body):
    calc_id = create(client, owner).json()["id"]
    kwargs = {"json": body} if body is not None else {}

    response = client.request(method, path.format(id=calc_id), **kwargs)

    assert response.status_code == 401
    assert response.json() == {"detail": "Not authenticated"}
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize(("method", "path", "body"), ROUTES)
def test_bad_or_expired_token_returns_401(client, owner, method, path, body):
    calc_id = create(client, owner).json()["id"]
    expired = create_access_token(uuid.UUID(owner["id"]), expires_delta=timedelta(minutes=-1))
    kwargs = {"json": body} if body is not None else {}

    for token in ("not-a-jwt", expired):
        response = client.request(
            method,
            path.format(id=calc_id),
            headers={"Authorization": f"Bearer {token}"},
            **kwargs,
        )
        assert response.status_code == 401
        assert response.json() == {"detail": "Invalid or expired token"}


# ----- Add: POST /calculations -------------------------------------------------------


@pytest.mark.parametrize(
    ("calculation_type", "expected"),
    [("Add", 10), ("Sub", 6), ("Multiply", 16), ("Divide", 4), ("divide", 4)],
)
def test_create_calculation(client, owner, calculation_type, expected):
    response = create(client, owner, type=calculation_type)

    assert response.status_code == 201
    body = response.json()
    assert body["type"] == calculation_type.capitalize()
    assert body["result"] == expected
    assert body["user_id"] == owner["id"]
    assert str(uuid.UUID(body["id"])) == body["id"]
    assert body["created_at"] and body["updated_at"]


def test_create_ignores_user_id_in_body(client, owner, other):
    """The owner comes from the token, never from the request body."""
    response = create(client, owner, user_id=other["id"])

    assert response.status_code == 201
    assert response.json()["user_id"] == owner["id"]
    assert client.get("/calculations", headers=other["headers"]).json() == []


def test_divide_by_zero_returns_422(client, owner):
    response = create(client, owner, b=0)
    assert response.status_code == 422
    assert "b must not be zero" in response.text


@pytest.mark.parametrize(
    "payload",
    [{"type": "Power"}, {"a": "abc"}, {"b": None}, {"type": None}, {"a": "inf"}],
)
def test_invalid_input_returns_422(client, owner, payload):
    assert create(client, owner, **payload).status_code == 422


def test_result_too_large_returns_422(client, owner):
    response = create(client, owner, a=1e308, b=10, type="Multiply")
    assert response.status_code == 422
    assert response.json()["detail"] == "Result is too large to store"


# ----- Browse and Read ---------------------------------------------------------------


def test_get_and_list_calculations(client, owner):
    mine = create(client, owner).json()

    assert client.get(f"/calculations/{mine['id']}", headers=owner["headers"]).json() == mine
    assert client.get("/calculations", headers=owner["headers"]).json() == [mine]


def test_browse_lists_oldest_first(client, owner):
    ids = {create(client, owner, type=t).json()["id"] for t in ("Add", "Sub", "Multiply")}
    listed = client.get("/calculations", headers=owner["headers"]).json()

    assert {c["id"] for c in listed} == ids
    # Sorted by created_at, then id. (Inside this test's single transaction
    # PostgreSQL's now() is the same for every row, so the id breaks the tie.)
    keys = [(c["created_at"], uuid.UUID(c["id"])) for c in listed]
    assert keys == sorted(keys)


def test_browse_only_shows_your_own_calculations(client, owner, other):
    mine = create(client, owner, type="Add").json()
    theirs = create(client, other, type="Sub").json()

    assert client.get("/calculations", headers=owner["headers"]).json() == [mine]
    assert client.get("/calculations", headers=other["headers"]).json() == [theirs]


def test_browse_ignores_user_id_query(client, owner, other):
    """The old ?user_id= filter can't be used to look at someone else's list."""
    create(client, other)
    response = client.get(f"/calculations?user_id={other['id']}", headers=owner["headers"])
    assert response.json() == []


def test_get_missing_calculation_returns_404(client, owner):
    response = client.get(f"/calculations/{uuid.uuid4()}", headers=owner["headers"])
    assert response.status_code == 404


def test_get_with_malformed_id_returns_422(client, owner):
    assert client.get("/calculations/42", headers=owner["headers"]).status_code == 422


# ----- Edit: PATCH /calculations/{id} ------------------------------------------------


def test_patch_recomputes_result(client, owner):
    calc = create(client, owner).json()

    response = client.patch(
        f"/calculations/{calc['id']}", json={"a": 20}, headers=owner["headers"]
    )

    assert response.status_code == 200
    body = response.json()
    assert (body["a"], body["b"], body["type"], body["result"]) == (20, 2, "Divide", 10)
    assert body["created_at"] == calc["created_at"]


def test_patch_divide_by_zero_returns_422(client, owner):
    calc = create(client, owner).json()

    response = client.patch(f"/calculations/{calc['id']}", json={"b": 0}, headers=owner["headers"])

    assert response.status_code == 422
    stored = client.get(f"/calculations/{calc['id']}", headers=owner["headers"]).json()
    assert stored["result"] == 4


def test_patch_needs_a_value(client, owner):
    calc = create(client, owner).json()
    response = client.patch(f"/calculations/{calc['id']}", json={}, headers=owner["headers"])
    assert response.status_code == 422


def test_patch_missing_calculation_returns_404(client, owner):
    response = client.patch(
        f"/calculations/{uuid.uuid4()}", json={"a": 1}, headers=owner["headers"]
    )
    assert response.status_code == 404


# ----- Delete: DELETE /calculations/{id} ---------------------------------------------


def test_delete_calculation_returns_204_and_removes_it(client, owner):
    calc = create(client, owner).json()

    response = client.delete(f"/calculations/{calc['id']}", headers=owner["headers"])

    assert response.status_code == 204
    assert response.content == b""
    assert client.get(f"/calculations/{calc['id']}", headers=owner["headers"]).status_code == 404
    assert client.get("/calculations", headers=owner["headers"]).json() == []


def test_delete_only_removes_that_calculation(client, owner):
    keep = create(client, owner, type="Add").json()
    gone = create(client, owner, type="Sub").json()

    assert client.delete(f"/calculations/{gone['id']}", headers=owner["headers"]).status_code == 204

    assert client.get("/calculations", headers=owner["headers"]).json() == [keep]
    summary = client.get(f"/users/{owner['id']}/calculations", headers=owner["headers"]).json()
    assert summary["calculation_count"] == 1
    assert [c["id"] for c in summary["calculations"]] == [keep["id"]]


def test_delete_keeps_the_user(client, owner):
    calc = create(client, owner).json()
    client.delete(f"/calculations/{calc['id']}", headers=owner["headers"])
    assert client.get(f"/users/{owner['id']}").status_code == 200


def test_delete_twice_returns_404(client, owner):
    calc = create(client, owner).json()

    assert client.delete(f"/calculations/{calc['id']}", headers=owner["headers"]).status_code == 204
    second = client.delete(f"/calculations/{calc['id']}", headers=owner["headers"])
    assert second.status_code == 404
    assert second.json()["detail"] == "Calculation not found"


def test_delete_missing_calculation_returns_404(client, owner):
    response = client.delete(f"/calculations/{uuid.uuid4()}", headers=owner["headers"])
    assert response.status_code == 404


def test_delete_with_malformed_id_returns_422(client, owner):
    assert client.delete("/calculations/42", headers=owner["headers"]).status_code == 422


def test_edit_after_delete_returns_404(client, owner):
    calc = create(client, owner).json()
    client.delete(f"/calculations/{calc['id']}", headers=owner["headers"])
    response = client.patch(f"/calculations/{calc['id']}", json={"a": 1}, headers=owner["headers"])
    assert response.status_code == 404


# ----- Someone else's calculation: 404, and nothing changes --------------------------


@pytest.mark.parametrize(
    ("method", "body"),
    [("GET", None), ("PATCH", {"a": 100}), ("DELETE", None)],
)
def test_other_users_calculation_looks_missing(client, owner, other, method, body):
    calc = create(client, owner).json()
    kwargs = {"json": body} if body is not None else {}

    response = client.request(
        method, f"/calculations/{calc['id']}", headers=other["headers"], **kwargs
    )

    assert response.status_code == 404
    assert response.json() == {"detail": "Calculation not found"}
    # The owner's calculation is untouched.
    assert client.get(f"/calculations/{calc['id']}", headers=owner["headers"]).json() == calc


# ----- Full BREAD cycle --------------------------------------------------------------


def test_full_bread_cycle(client, owner):
    headers = owner["headers"]

    # Add
    added = client.post(
        "/calculations", json={"a": 6, "b": 3, "type": "Multiply"}, headers=headers
    )
    assert added.status_code == 201
    calc_id = added.json()["id"]
    assert added.json()["result"] == 18

    # Browse
    assert [c["id"] for c in client.get("/calculations", headers=headers).json()] == [calc_id]

    # Read
    read = client.get(f"/calculations/{calc_id}", headers=headers)
    assert read.status_code == 200
    assert read.json() == added.json()

    # Edit
    edited = client.patch(f"/calculations/{calc_id}", json={"a": 10, "b": 5}, headers=headers)
    assert edited.status_code == 200
    assert (edited.json()["a"], edited.json()["b"], edited.json()["result"]) == (10, 5, 50)
    assert client.get(f"/calculations/{calc_id}", headers=headers).json()["result"] == 50

    # Delete
    assert client.delete(f"/calculations/{calc_id}", headers=headers).status_code == 204
    assert client.get(f"/calculations/{calc_id}", headers=headers).status_code == 404
    assert client.get("/calculations", headers=headers).json() == []
