"""Shape of the error answers raised with HTTPException, for the OpenAPI docs."""

from typing import Any

from pydantic import BaseModel


class ErrorMessage(BaseModel):
    """Body of a 401, 404, 409 or 429 answer, e.g. ``{"detail": "User not found"}``."""

    detail: str


def error_responses(*codes: int) -> dict[int | str, dict[str, Any]]:
    """Build a route's ``responses=`` entry so /docs lists these error codes."""
    descriptions = {
        400: "The request can't be carried out (e.g. wrong current password)",
        401: "Missing, invalid or expired credentials",
        404: "Not found",
        409: "Conflict with existing data",
        429: "Too many attempts; wait for the number of seconds in the Retry-After header",
    }
    return {code: {"model": ErrorMessage, "description": descriptions[code]} for code in codes}
