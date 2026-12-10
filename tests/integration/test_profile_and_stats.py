"""Integration tests (real PostgreSQL) for the two newest features:

* PATCH /users/me and POST /users/me/password (User Profile & Password Change)
* GET /calculations/stats (Report/History)
"""

import uuid

import pytest
from sqlalchemy import inspect, select

from app.auth.security import verify_password
from app.database import engine
from app.models import User

pytestmark = pytest.mark.integration

PASSWORD = "Secret123"
NEW_PASSWORD = "Better456"


def db_user(db_session, user_id) -> User:
    db_session.expire_all()  # read what the route actually saved
    return db_session.scalars(select(User).where(User.id == uuid.UUID(user_id))).one()


def login(client, username, password):
    return client.post("/users/login", json={"username": username, "password": password})


# ----- PATCH /users/me -------------------------------------------------------------


def test_update_username_and_email_is_saved(client, db_session, make_user):
    user = make_user("before_name")

    response = client.patch(
        "/users/me",
        json={"username": "After.Name", "email": "After@Example.com"},
        headers=user["headers"],
    )

    assert response.status_code == 200
    body = response.json()
    assert (body["id"], body["username"], body["email"]) == (
        user["id"], "after.name", "after@example.com"
    )
    saved = db_user(db_session, user["id"])
    assert (saved.username, saved.email) == ("after.name", "after@example.com")
    # GET /users/me sees the change, and the old token still works.
    assert client.get("/users/me", headers=user["headers"]).json()["username"] == "after.name"


def test_update_only_email_keeps_username(client, db_session, make_user):
    user = make_user("keep_name")
    response = client.patch("/users/me", json={"email": "fresh@example.com"},
                            headers=user["headers"])
    assert response.status_code == 200
    saved = db_user(db_session, user["id"])
    assert (saved.username, saved.email) == ("keep_name", "fresh@example.com")


def test_can_log_in_with_new_username(client, make_user):
    user = make_user("old_login")
    client.patch("/users/me", json={"username": "new_login"}, headers=user["headers"])
    assert login(client, "new_login", PASSWORD).status_code == 200
    assert login(client, "old_login", PASSWORD).status_code == 401


@pytest.mark.parametrize(
    "changes", [{"username": "taken_name"}, {"email": "taken_name@example.com"}]
)
def test_update_to_a_taken_username_or_email_is_409(client, db_session, make_user, changes):
    make_user("taken_name")
    user = make_user("second_user")

    response = client.patch("/users/me", json=changes, headers=user["headers"])

    assert response.status_code == 409
    assert response.json() == {"detail": "Username or email already registered"}
    saved = db_user(db_session, user["id"])
    assert (saved.username, saved.email) == ("second_user", "second_user@example.com")


def test_update_to_own_current_values_is_fine(client, make_user):
    user = make_user("same_name")
    response = client.patch("/users/me", json={"username": "same_name"}, headers=user["headers"])
    assert response.status_code == 200


@pytest.mark.parametrize(
    "body", [{}, {"username": "ab"}, {"email": "nope"}, {"username": "ok_name", "id": "x"}]
)
def test_bad_profile_update_is_422(client, make_user, body):
    user = make_user("bad_update")
    response = client.patch("/users/me", json=body, headers=user["headers"])
    assert response.status_code == 422


def test_profile_update_needs_a_token(client):
    response = client.patch("/users/me", json={"username": "nobody"})
    assert response.status_code == 401


# ----- POST /users/me/password -----------------------------------------------------


def change(client, headers, current=PASSWORD, new=NEW_PASSWORD):
    return client.post(
        "/users/me/password",
        json={"current_password": current, "new_password": new, "confirm_password": new},
        headers=headers,
    )


def test_password_change_stores_a_new_hash(client, db_session, make_user):
    user = make_user("pw_owner")
    old_hash = db_user(db_session, user["id"]).password_hash

    response = change(client, user["headers"])

    assert response.status_code == 200
    assert response.json() == {
        "detail": "Password changed. Please log in again with your new password."
    }
    saved = db_user(db_session, user["id"])
    assert saved.password_hash != old_hash
    assert saved.password_hash != NEW_PASSWORD  # hashed, never stored as text
    assert verify_password(NEW_PASSWORD, saved.password_hash)
    assert not verify_password(PASSWORD, saved.password_hash)
    assert saved.token_version == 1


def test_old_token_stops_working_after_password_change(client, make_user):
    user = make_user("pw_token")
    change(client, user["headers"])

    for method, path in [("get", "/users/me"), ("get", "/calculations"),
                         ("get", "/calculations/stats")]:
        response = client.request(method, path, headers=user["headers"])
        assert response.status_code == 401
        assert response.json() == {"detail": "Your password was changed. Please log in again."}


def test_log_in_again_with_new_password_only(client, make_user):
    user = make_user("pw_relogin")
    change(client, user["headers"])

    assert login(client, "pw_relogin", PASSWORD).status_code == 401
    new_login = login(client, "pw_relogin", NEW_PASSWORD)
    assert new_login.status_code == 200
    headers = {"Authorization": f"Bearer {new_login.json()['access_token']}"}
    assert client.get("/users/me", headers=headers).json()["username"] == "pw_relogin"
    # The email login page (POST /login) accepts the new password too.
    assert client.post(
        "/login", json={"email": "pw_relogin@example.com", "password": NEW_PASSWORD}
    ).status_code == 200


def test_second_password_change_needs_the_new_token(client, db_session, make_user):
    user = make_user("pw_twice")
    change(client, user["headers"])
    token = login(client, "pw_twice", NEW_PASSWORD).json()["access_token"]

    response = change(client, {"Authorization": f"Bearer {token}"},
                      current=NEW_PASSWORD, new="Third789x")

    assert response.status_code == 200
    assert db_user(db_session, user["id"]).token_version == 2


def test_wrong_current_password_is_400_and_changes_nothing(client, db_session, make_user):
    user = make_user("pw_wrong")
    old_hash = db_user(db_session, user["id"]).password_hash

    response = change(client, user["headers"], current="Wrong1234")

    assert response.status_code == 400
    assert response.json() == {"detail": "Current password is incorrect"}
    saved = db_user(db_session, user["id"])
    assert (saved.password_hash, saved.token_version) == (old_hash, 0)
    assert client.get("/users/me", headers=user["headers"]).status_code == 200


@pytest.mark.parametrize(
    "body",
    [
        {"current_password": PASSWORD, "new_password": "weak"},
        {"current_password": PASSWORD, "new_password": "nouppercase1"},
        {"current_password": PASSWORD, "new_password": PASSWORD},
        {"current_password": PASSWORD, "new_password": NEW_PASSWORD, "confirm_password": "Other123"},
        {"new_password": NEW_PASSWORD},
    ],
)
def test_bad_password_change_is_422(client, db_session, make_user, body):
    user = make_user("pw_bad")
    response = client.post("/users/me/password", json=body, headers=user["headers"])
    assert response.status_code == 422
    assert db_user(db_session, user["id"]).token_version == 0


def test_password_change_needs_a_token(client):
    response = client.post(
        "/users/me/password", json={"current_password": PASSWORD, "new_password": NEW_PASSWORD}
    )
    assert response.status_code == 401


# ----- GET /calculations/stats -----------------------------------------------------


def add(client, user, a, b, type_):
    response = client.post("/calculations", json={"a": a, "b": b, "type": type_},
                           headers=user["headers"])
    assert response.status_code == 201
    return response.json()


def stats(client, user):
    response = client.get("/calculations/stats", headers=user["headers"])
    assert response.status_code == 200
    return response.json()


def test_stats_for_a_new_user_are_empty(client, make_user):
    body = stats(client, make_user("stats_empty"))
    assert body == {
        "total": 0,
        "by_type": {"Add": 0, "Sub": 0, "Multiply": 0, "Divide": 0, "Power": 0, "Modulus": 0},
        "most_used_type": None,
        "average_a": None,
        "average_b": None,
        "average_result": None,
        "first_calculation_at": None,
        "last_calculation_at": None,
    }


def test_stats_count_and_average_the_users_calculations(client, make_user):
    user = make_user("stats_owner")
    first = add(client, user, 2, 3, "Add")      # 5
    add(client, user, 10, 4, "Sub")             # 6
    last = add(client, user, 6, 2, "Add")       # 8

    body = stats(client, user)

    assert body["total"] == 3
    assert body["by_type"] == {"Add": 2, "Sub": 1, "Multiply": 0, "Divide": 0,
                               "Power": 0, "Modulus": 0}
    assert body["most_used_type"] == "Add"
    assert body["average_a"] == pytest.approx(6)
    assert body["average_b"] == pytest.approx(3)
    assert body["average_result"] == pytest.approx(19 / 3)
    assert body["first_calculation_at"] == first["created_at"]
    assert body["last_calculation_at"] == last["created_at"]


def test_stats_follow_edits_and_deletes(client, make_user):
    user = make_user("stats_changes")
    calc = add(client, user, 2, 3, "Add")
    other = add(client, user, 9, 3, "Divide")

    response = client.patch(f"/calculations/{calc['id']}", json={"a": 10},
                            headers=user["headers"])           # 10 + 3 = 13
    assert response.status_code == 200
    body = stats(client, user)
    assert body["total"] == 2
    assert body["average_a"] == pytest.approx((10 + 9) / 2)
    assert body["average_result"] == pytest.approx((13 + 3) / 2)
    assert body["last_calculation_at"] == other["created_at"]  # edits don't add a calculation

    client.delete(f"/calculations/{other['id']}", headers=user["headers"])
    body = stats(client, user)
    assert body["total"] == 1
    assert body["by_type"]["Divide"] == 0
    assert body["most_used_type"] == "Add"
    assert body["average_result"] == pytest.approx(13)


def test_stats_only_count_the_callers_own_calculations(client, make_user):
    owner = make_user("stats_mine")
    stranger = make_user("stats_theirs")
    add(client, owner, 1, 1, "Add")
    add(client, stranger, 100, 100, "Power")
    add(client, stranger, 7, 2, "Modulus")

    assert stats(client, owner)["total"] == 1
    assert stats(client, owner)["average_a"] == 1
    assert stats(client, stranger)["total"] == 2
    assert stats(client, stranger)["by_type"]["Add"] == 0


def test_stats_with_huge_values_do_not_overflow(client, make_user):
    user = make_user("stats_big")
    add(client, user, 1.5e308, 0, "Add")
    add(client, user, 1.5e308, 0, "Add")

    body = stats(client, user)
    assert body["average_a"] == pytest.approx(1.5e308)
    assert body["average_result"] == pytest.approx(1.5e308)


def test_stats_route_is_not_taken_for_a_calculation_id(client, make_user):
    # /calculations/stats must not be read as /calculations/{calculation_id}.
    response = client.get("/calculations/stats", headers=make_user("stats_route")["headers"])
    assert response.status_code == 200
    assert "total" in response.json()


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer not-a-token"}])
def test_stats_need_a_valid_token(client, headers):
    assert client.get("/calculations/stats", headers=headers).status_code == 401


# ----- Migration 0003 --------------------------------------------------------------


def test_users_table_has_token_version_column():
    columns = {c["name"]: c for c in inspect(engine).get_columns("users")}
    column = columns["token_version"]
    assert column["nullable"] is False
    assert "0" in str(column["default"])


def test_new_users_start_at_token_version_zero(client, db_session, make_user):
    assert db_user(db_session, make_user("version_zero")["id"]).token_version == 0
