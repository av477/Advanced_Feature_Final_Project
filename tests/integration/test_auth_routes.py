"""API tests for POST /register and POST /login (used by register.html and login.html)."""

import pytest
from sqlalchemy import select

from app.auth.security import verify_password
from app.auth.tokens import decode_access_token
from app.models import User

pytestmark = pytest.mark.integration

EMAIL = "jane.doe@example.com"
PASSWORD = "Secret123"


def register(client, **fields):
    return client.post("/register", json={"email": EMAIL, "password": PASSWORD, **fields})


def login(client, email=EMAIL, password=PASSWORD):
    return client.post("/login", json={"email": email, "password": password})


# ----- pages ----------------------------------------------------------------------


@pytest.mark.parametrize(("path", "title"), [("/register", "Register"), ("/login", "Log in")])
def test_pages_are_served(client, path, title):
    response = client.get(path)
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert f"<title>{title}</title>" in response.text


# ----- POST /register -------------------------------------------------------------


def test_register_returns_201_with_jwt(client):
    response = register(client, confirm_password=PASSWORD)

    assert response.status_code == 201
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["user"]["email"] == EMAIL
    assert str(decode_access_token(body["access_token"])) == body["user"]["id"]
    assert "password" not in body["user"] and "password_hash" not in body["user"]


def test_register_stores_only_a_bcrypt_hash(client, db_session):
    register(client)

    user = db_session.scalar(select(User).where(User.email == EMAIL))
    assert user.password_hash.startswith("$2b$")
    assert verify_password(PASSWORD, user.password_hash)


def test_register_makes_username_from_email(client):
    assert register(client, email="Jane.Doe+News@Example.com").json()["user"]["username"] == "jane.doenews"


def test_register_adds_suffix_when_username_is_taken(client):
    first = register(client, email="sam@example.com").json()["user"]["username"]
    second = register(client, email="sam@example.org").json()["user"]["username"]

    assert first == "sam"
    assert second.startswith("sam-") and len(second) == len("sam-") + 6


def test_register_pads_very_short_username(client):
    assert register(client, email="a@example.com").json()["user"]["username"] == "auser"


def test_register_accepts_explicit_username(client):
    assert register(client, username="JaneD").json()["user"]["username"] == "janed"


def test_register_duplicate_email_returns_409(client):
    assert register(client).status_code == 201

    response = register(client, email=EMAIL.upper())
    assert response.status_code == 409
    assert response.json()["detail"] == "Username or email already registered"


def test_register_taken_username_returns_409(client):
    assert register(client, username="jane").status_code == 201
    assert register(client, email="other@example.com", username="jane").status_code == 409


@pytest.mark.parametrize(
    ("fields", "field"),
    [
        ({"password": "Ab1"}, "password"),              # too short
        ({"password": "alllowercase1"}, "password"),    # weak
        ({"email": "not-an-email"}, "email"),
        ({"username": "x"}, "username"),
    ],
)
def test_register_bad_input_returns_400(client, fields, field):
    response = register(client, **fields)

    assert response.status_code == 400
    assert response.json()["detail"][0]["loc"] == ["body", field]


def test_register_passwords_must_match(client):
    response = register(client, confirm_password="Secret124")

    assert response.status_code == 400
    assert "passwords do not match" in response.json()["detail"][0]["msg"]


def test_register_missing_body_returns_400(client):
    assert client.post("/register", json={}).status_code == 400


# ----- POST /login ----------------------------------------------------------------


def test_login_with_valid_credentials_returns_jwt(client):
    user_id = register(client).json()["user"]["id"]

    response = login(client)

    assert response.status_code == 200
    body = response.json()
    assert body["user"]["id"] == user_id
    assert str(decode_access_token(body["access_token"])) == user_id


def test_login_token_works_on_protected_route(client):
    register(client)
    token = login(client).json()["access_token"]

    me = client.get("/users/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["email"] == EMAIL


def test_login_email_is_case_insensitive(client):
    register(client)
    assert login(client, email="  JANE.DOE@Example.com ").status_code == 200


@pytest.mark.parametrize(
    ("email", "password"),
    [(EMAIL, "Wrong1234"), (EMAIL, PASSWORD.lower()), ("nobody@example.com", PASSWORD)],
)
def test_login_invalid_credentials_returns_401(client, email, password):
    register(client)

    response = login(client, email=email, password=password)

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid email or password"}
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize("payload", [{}, {"email": EMAIL}, {"email": "", "password": "x"}])
def test_login_missing_fields_returns_400(client, payload):
    assert client.post("/login", json=payload).status_code == 400
