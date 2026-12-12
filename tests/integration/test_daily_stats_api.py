"""GET /calculations/stats/daily (chart data) against real PostgreSQL."""

from datetime import date, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import text

pytestmark = pytest.mark.integration


def add(client, user, a=1, b=2, operation="Add") -> str:
    response = client.post(
        "/calculations", json={"a": a, "b": b, "type": operation}, headers=user["headers"]
    )
    assert response.status_code == 201
    return response.json()["id"]


def move_back(db_session, calc_id: str, interval: str) -> None:
    """Pretend a calculation was made ``interval`` earlier (e.g. '3 days')."""
    db_session.execute(
        text("UPDATE calculations SET created_at = created_at - CAST(:i AS interval) WHERE id = :id"),
        {"i": interval, "id": calc_id},
    )
    db_session.flush()


def db_today(db_session, tz: str) -> date:
    return db_session.execute(text("SELECT date(timezone(:tz, now()))"), {"tz": tz}).scalar_one()


def daily(client, user, **params):
    response = client.get("/calculations/stats/daily", params=params, headers=user["headers"])
    assert response.status_code == 200, response.text
    return response.json()


def test_new_user_gets_30_empty_days_ending_today(client, db_session, make_user):
    user = make_user()

    body = daily(client, user)

    assert body["days"] == 30
    assert body["timezone"] == "UTC"
    assert body["total"] == 0
    assert len(body["daily"]) == 30
    assert all(entry["count"] == 0 for entry in body["daily"])
    today = db_today(db_session, "UTC")
    assert body["daily"][-1]["day"] == today.isoformat()
    assert body["daily"][0]["day"] == (today - timedelta(days=29)).isoformat()


def test_counts_land_on_the_right_days(client, db_session, make_user):
    user = make_user()
    add(client, user)
    add(client, user, 2, 3, "Power")
    move_back(db_session, add(client, user), "2 days")
    move_back(db_session, add(client, user), "6 days")

    body = daily(client, user, days=7)

    assert [entry["count"] for entry in body["daily"]] == [1, 0, 0, 0, 1, 0, 2]
    assert body["total"] == 4


def test_older_calculations_are_left_out(client, db_session, make_user):
    user = make_user()
    add(client, user)
    move_back(db_session, add(client, user), "7 days")    # just outside a 7-day window

    body = daily(client, user, days=7)

    assert body["total"] == 1
    assert len(body["daily"]) == 7


@pytest.mark.parametrize("days", [1, 7, 90, 366])
def test_days_parameter(client, make_user, days):
    user = make_user()
    add(client, user)

    body = daily(client, user, days=days)

    assert len(body["daily"]) == days
    assert body["daily"][-1]["count"] == 1


def test_days_are_counted_in_the_users_time_zone(client, db_session, make_user):
    """UTC-12 and UTC+14 are 26 hours apart, so the same moment is always on a
    different calendar date in each: the calculation must move with the zone."""
    user = make_user()
    calc_id = add(client, user)
    move_back(db_session, calc_id, "2 days")
    created = db_session.execute(
        text("SELECT created_at FROM calculations WHERE id = :id"), {"id": calc_id}
    ).scalar_one()

    days_with_it = {}
    for tz in ("Etc/GMT+12", "Etc/GMT-14"):
        body = daily(client, user, days=7, tz=tz)
        assert body["timezone"] == tz
        assert body["daily"][-1]["day"] == db_today(db_session, tz).isoformat()
        [day] = [entry["day"] for entry in body["daily"] if entry["count"]]
        assert day == created.astimezone(ZoneInfo(tz)).date().isoformat()
        days_with_it[tz] = day

    assert days_with_it["Etc/GMT+12"] != days_with_it["Etc/GMT-14"]


def test_only_the_callers_calculations_are_counted(client, make_user):
    alice, bob = make_user("alice"), make_user("bob")
    add(client, alice)
    add(client, alice)
    add(client, bob)

    assert daily(client, alice)["total"] == 2
    assert daily(client, bob)["total"] == 1


def test_counts_follow_deletes(client, make_user):
    user = make_user()
    calc_id = add(client, user)
    add(client, user)
    assert client.delete(f"/calculations/{calc_id}", headers=user["headers"]).status_code == 204

    assert daily(client, user)["total"] == 1


@pytest.mark.parametrize(
    "params",
    [{"days": 0}, {"days": 367}, {"days": -5}, {"days": "abc"},
     {"tz": "Mars/Base"}, {"tz": ""}, {"tz": "localtime"}, {"tz": "x" * 65}],
)
def test_bad_parameters_are_422(client, make_user, params):
    user = make_user()
    response = client.get("/calculations/stats/daily", params=params, headers=user["headers"])
    assert response.status_code == 422


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer not-a-token"}])
def test_needs_a_valid_token(client, headers):
    assert client.get("/calculations/stats/daily", headers=headers).status_code == 401
