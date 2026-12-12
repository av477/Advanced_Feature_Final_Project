"""Database operations for users."""

import re
import secrets
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.auth.security import hash_password, verify_password
from app.models import User
from app.schemas import ProfileUpdate, UserCreate


class DuplicateUserError(Exception):
    """Raised when the username or email is already registered."""


def create_user(db: Session, user_in: UserCreate) -> User:
    """Hash the password and insert a new user. Raises DuplicateUserError on conflict."""
    user = User(
        username=user_in.username,
        email=user_in.email,
        password_hash=hash_password(user_in.password),
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:
        # The UNIQUE constraints on the table are the source of truth, which
        # also covers two requests racing to register the same name.
        db.rollback()
        raise DuplicateUserError("Username or email already registered") from exc
    db.refresh(user)
    return user


def username_from_email(db: Session, email: str) -> str:
    """Make a free username from an email: "Jane.Doe+x@site.com" -> "jane.doex".

    A short random suffix is added when the name is already taken.
    """
    base = re.sub(r"[^a-z0-9_.-]", "", email.split("@", 1)[0].lower())[:40]
    if len(base) < 3:
        base = f"{base}user"
    candidate = base
    while db.scalar(select(User.id).where(User.username == candidate)) is not None:
        candidate = f"{base}-{secrets.token_hex(3)}"
    return candidate


def get_user(db: Session, user_id: UUID) -> User | None:
    return db.get(User, user_id)


def get_user_with_calculations(db: Session, user_id: UUID) -> User | None:
    """Load a user and all their calculations in two queries.

    Without ``selectinload``, ``user.calculations`` would be loaded lazily,
    with an extra query the first time it's used. ``selectinload`` fetches
    them right away with one ``SELECT ... WHERE user_id IN (...)``, which also
    stays at two queries when loading many users at once (no "N+1" problem).
    """
    query = select(User).where(User.id == user_id).options(selectinload(User.calculations))
    return db.scalar(query)


def get_user_by_login(db: Session, login: str) -> User | None:
    """Find a user by username or email (case-insensitive, both are stored lowercase)."""
    login = login.strip().lower()
    return db.scalar(select(User).where(or_(User.username == login, User.email == login)))


def authenticate_user(db: Session, login: str, password: str) -> User | None:
    """Return the user if the password matches, otherwise None."""
    user = get_user_by_login(db, login)
    if user is None or not verify_password(password, user.password_hash):
        return None
    return user


# ----- Profile and password change (final project) ---------------------------


class WrongPasswordError(Exception):
    """Raised when the current password given for a password change is wrong."""


def update_profile(db: Session, user: User, changes: ProfileUpdate) -> User:
    """Change the username and/or email. Raises DuplicateUserError if taken.

    Like registration, the UNIQUE constraints decide what "taken" means, so
    two people racing for the same name can't both get it.
    """
    if changes.username is not None:
        user.username = changes.username
    if changes.email is not None:
        user.email = changes.email
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()  # also restores the old values on ``user``
        raise DuplicateUserError("Username or email already registered") from exc
    db.refresh(user)
    return user


def change_password(db: Session, user: User, current_password: str, new_password: str) -> None:
    """Check the current password, store a hash of the new one, and log out
    every existing session by bumping ``token_version``.

    Raises WrongPasswordError if ``current_password`` doesn't match.
    """
    if not verify_password(current_password, user.password_hash):
        raise WrongPasswordError("Current password is incorrect")
    user.password_hash = hash_password(new_password)
    user.token_version += 1
    db.commit()
