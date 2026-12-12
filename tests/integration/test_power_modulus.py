"""Integration tests for Power and Modulus against real PostgreSQL.

They cover the BREAD routes with the new types, what is stored in the table,
the database's own CHECK constraints, and the 0002 migration.
"""

import uuid

import pytest
from alembic import command
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError

from app.database import engine
from app.models import Calculation, Modulus, Power, User
from app.operations import get_calculation
from tests.migrations import alembic_config

pytestmark = pytest.mark.integration


@pytest.fixture
def owner(make_user):
    return make_user("power_mod")


def create(client, user, **payload):
    return client.post("/calculations", json=payload, headers=user["headers"])


def stored_row(db, calculation_id):
    return db.execute(
        text("SELECT type, a, b, result FROM calculations WHERE id = :id"),
        {"id": uuid.UUID(calculation_id)},
    ).one()


# ----- Add + Read + Browse -----------------------------------------------------------


@pytest.mark.parametrize(
    ("calculation_type", "a", "b", "expected"),
    [
        ("Power", 2, 10, 1024),
        ("Power", 9, 0.5, 3),
        ("power", 2, -2, 0.25),
        ("Modulus", 17, 5, 2),
        ("Modulus", -7, 3, 2),
        ("MODULUS", 5.5, 2, 1.5),
    ],
)
def test_create_and_read_new_types(
    client, db_session, owner, calculation_type, a, b, expected
):
    response = create(client, owner, a=a, b=b, type=calculation_type)

    assert response.status_code == 201
    body = response.json()
    assert body["type"] == calculation_type.capitalize()
    assert body["result"] == pytest.approx(expected)
    # Stored in the table as the canonical type name with its result.
    assert stored_row(db_session, body["id"]) == (body["type"], a, b, pytest.approx(expected))
    # Readable again through Read and Browse.
    read = client.get(f"/calculations/{body['id']}", headers=owner["headers"])
    assert read.json() == body
    assert client.get("/calculations", headers=owner["headers"]).json() == [body]


def test_database_loads_the_right_subclass(client, db_session, owner):
    power_id = create(client, owner, a=2, b=3, type="Power").json()["id"]
    mod_id = create(client, owner, a=7, b=4, type="Modulus").json()["id"]
    db_session.expunge_all()

    power = get_calculation(db_session, uuid.UUID(power_id))
    modulus = get_calculation(db_session, uuid.UUID(mod_id))
    assert (type(power), power.result) == (Power, 8)
    assert (type(modulus), modulus.result) == (Modulus, 3)
    assert db_session.scalars(select(Power.id)).all() == [power.id]


def test_calculate_without_saving(client):
    response = client.post("/calculate", json={"a": 3, "b": 4, "type": "Power"})
    assert response.json() == {"a": 3, "b": 4, "type": "Power", "result": 81}
    response = client.post("/calculate", json={"a": 20, "b": 6, "type": "Modulus"})
    assert response.json()["result"] == 2


# ----- Edit ----------------------------------------------------------------------------


def test_patch_power_recomputes(client, db_session, owner):
    calc = create(client, owner, a=2, b=3, type="Power").json()

    response = client.patch(
        f"/calculations/{calc['id']}", json={"b": 8}, headers=owner["headers"]
    )

    assert response.status_code == 200
    assert response.json()["result"] == 256
    assert stored_row(db_session, calc["id"]) == ("Power", 2, 8, 256)


def test_patch_modulus_recomputes(client, owner):
    calc = create(client, owner, a=17, b=5, type="Modulus").json()
    response = client.patch(
        f"/calculations/{calc['id']}", json={"a": 23}, headers=owner["headers"]
    )
    assert response.json()["result"] == 3


# ----- Errors: nothing stored, nothing changed ----------------------------------------


@pytest.mark.parametrize(
    ("payload", "detail"),
    [
        ({"a": 0, "b": -1, "type": "Power"}, "Cannot raise 0 to a negative power"),
        (
            {"a": -8, "b": 0.5, "type": "Power"},
            "A negative number can only be raised to a whole-number power",
        ),
        ({"a": 10, "b": 400, "type": "Power"}, "Result is too large to store"),
    ],
)
def test_power_errors_return_422(client, db_session, owner, payload, detail):
    response = create(client, owner, **payload)
    assert response.status_code == 422
    assert response.json() == {"detail": detail}
    assert db_session.scalar(text("SELECT count(*) FROM calculations")) == 0


def test_modulus_by_zero_returns_422(client, db_session, owner):
    response = create(client, owner, a=5, b=0, type="Modulus")
    assert response.status_code == 422
    error = response.json()["detail"][0]
    assert error["loc"] == ["body"]
    assert "b must not be zero for Modulus" in error["msg"]
    assert db_session.scalar(text("SELECT count(*) FROM calculations")) == 0


@pytest.mark.parametrize(
    ("start", "changes", "detail"),
    [
        ({"a": 5, "b": 2, "type": "Modulus"}, {"b": 0}, "Cannot take the modulus by zero"),
        ({"a": 0, "b": 2, "type": "Power"}, {"b": -3}, "Cannot raise 0 to a negative power"),
        ({"a": 10, "b": 2, "type": "Power"}, {"b": 999}, "Result is too large to store"),
    ],
)
def test_invalid_patch_leaves_row_unchanged(client, db_session, owner, start, changes, detail):
    calc = create(client, owner, **start).json()

    response = client.patch(
        f"/calculations/{calc['id']}", json=changes, headers=owner["headers"]
    )

    assert response.status_code == 422
    assert response.json() == {"detail": detail}
    assert stored_row(db_session, calc["id"])[1:] == (start["a"], start["b"], calc["result"])


def test_new_types_still_need_a_login(client):
    response = client.post("/calculations", json={"a": 2, "b": 3, "type": "Power"})
    assert response.status_code == 401


# ----- Database CHECK constraints (second line of defence) -----------------------------


def insert_raw(db, calculation_type, b):
    user = User(username=f"raw_{uuid.uuid4().hex[:8]}", email=f"{uuid.uuid4().hex[:8]}@x.com",
                password_hash="x")
    db.add(user)
    db.commit()
    db.execute(
        text(
            "INSERT INTO calculations (id, user_id, type, a, b, result) "
            "VALUES (:id, :user_id, :type, 1, :b, 0)"
        ),
        {"id": uuid.uuid4(), "user_id": user.id, "type": calculation_type, "b": b},
    )
    db.commit()


@pytest.mark.parametrize("calculation_type", ["Power", "Modulus"])
def test_database_accepts_new_types(db_session, calculation_type):
    insert_raw(db_session, calculation_type, 2)
    assert db_session.scalar(select(Calculation.type)) == calculation_type


@pytest.mark.parametrize("zero", [0, -0.0])
def test_database_rejects_modulus_by_zero(db_session, zero):
    with pytest.raises(IntegrityError, match="ck_calculations_no_zero_divisor"):
        insert_raw(db_session, "Modulus", zero)
    db_session.rollback()


def test_database_still_rejects_unknown_types(db_session):
    with pytest.raises(IntegrityError, match="ck_calculations_type"):
        insert_raw(db_session, "Root", 1)
    db_session.rollback()


# ----- Migration 0002 ------------------------------------------------------------------


def check_constraints():
    return {
        c["name"]: c["sqltext"] for c in inspect(engine).get_check_constraints("calculations")
    }


def test_migration_widens_the_check_constraints():
    checks = check_constraints()
    assert "'Power'" in checks["ck_calculations_type"]
    assert "'Modulus'" in checks["ck_calculations_type"]
    assert "'Modulus'" in checks["ck_calculations_no_zero_divisor"]


def test_downgrade_to_0001_restores_the_old_checks():
    config = alembic_config()
    try:
        command.downgrade(config, "0001")
        checks = check_constraints()
        assert "'Power'" not in checks["ck_calculations_type"]
        assert "'Modulus'" not in checks["ck_calculations_no_zero_divisor"]
    finally:
        command.upgrade(config, "head")
    assert "'Power'" in check_constraints()["ck_calculations_type"]
