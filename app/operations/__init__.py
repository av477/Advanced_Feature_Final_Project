"""Database operations used by the API."""

from app.operations.calculations import (
    UserNotFoundError,
    create_calculation,
    delete_calculation,
    get_calculation,
    list_calculations,
    update_calculation,
)
from app.operations.stats import TypeSummary, calculation_stats, summarize
from app.operations.users import (
    DuplicateUserError,
    WrongPasswordError,
    authenticate_user,
    change_password,
    create_user,
    get_user,
    get_user_by_login,
    get_user_with_calculations,
    update_profile,
)

__all__ = [
    "DuplicateUserError",
    "TypeSummary",
    "UserNotFoundError",
    "WrongPasswordError",
    "authenticate_user",
    "calculation_stats",
    "change_password",
    "create_calculation",
    "create_user",
    "delete_calculation",
    "get_calculation",
    "get_user",
    "get_user_by_login",
    "get_user_with_calculations",
    "list_calculations",
    "summarize",
    "update_calculation",
    "update_profile",
]
