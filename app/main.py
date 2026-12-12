"""FastAPI application: calculator, register and login pages, users and calculations.

Pages: GET / (calculator), GET /my-calculations (BREAD and usage summary),
       GET /profile (profile and password change), GET /register, GET /login.
Auth:  POST /register and POST /login return a JWT (bad input -> 400,
       wrong password -> 401). /users/register and /users/login are the
       older username-based versions and still work.

Calculation routes follow BREAD. Every one needs ``Authorization: Bearer
<token>`` (401 without it) and only ever touches the logged-in user's own
calculations:
    Browse  GET    /calculations            the user's calculations, oldest first
    Read    GET    /calculations/{id}
    Edit    PATCH  /calculations/{id}       new a and/or b; the result is recomputed
    Add     POST   /calculations            {"a", "b", "type"}; the owner comes from the token
    Delete  DELETE /calculations/{id}
Another user's calculation answers 404, exactly like one that doesn't exist,
so the API never reveals which ids belong to someone else.

Final project additions (all need a login):
    GET   /calculations/stats   usage report: totals, counts per type, averages
    PATCH /users/me             change username and/or email
    POST  /users/me/password    change password; every existing token stops working
"""

from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.auth import rate_limit
from app.auth.tokens import create_access_token, get_current_user
from app.calculations.types import CalculationError
from app.config import get_settings
from app.database import get_db
from app.models import Calculation, User
from app.operations.calculations import (
    create_calculation,
    delete_calculation,
    get_calculation,
    list_calculations,
    update_calculation,
)
from app.operations.stats import calculation_stats, daily_stats
from app.operations.users import (
    DuplicateUserError,
    WrongPasswordError,
    authenticate_user,
    change_password,
    create_user,
    get_user,
    get_user_with_calculations,
    update_profile,
    username_from_email,
)
from app.schemas import (
    CalculationBase,
    CalculationCreate,
    CalculationRead,
    CalculationResult,
    CalculationStats,
    CalculationUpdate,
    DailyStats,
    LoginRequest,
    Message,
    PasswordChange,
    ProfileUpdate,
    RegisterRequest,
    TimeZoneName,
    Token,
    UserCalculations,
    UserCreate,
    UserLogin,
    UserRead,
)
from app.schemas.calculation import DAILY_STATS_MAX_DAYS
from app.schemas.errors import error_responses
from app.security_headers import add_security_headers

templates = Jinja2Templates(directory=Path(__file__).parent / "templates")


# The tables are created and changed by Alembic migrations
# ("alembic upgrade head"), not by the app itself.
app = FastAPI(title="Calculation Model", version="4.0.0")

# Content-Security-Policy and other security headers on every response.
app.middleware("http")(add_security_headers)

# The register and login forms answer bad input with 400 Bad Request; the
# other API routes keep FastAPI's usual 422.
FORM_ROUTES = {"/register", "/login"}
BAD_REQUEST_DOC = {400: {"description": "Invalid input (same body as a 422 validation error)"}}


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    if request.url.path in FORM_ROUTES:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"detail": jsonable_encoder(exc.errors())},
        )
    return await request_validation_exception_handler(request, exc)


def calculation_error(exc: CalculationError) -> HTTPException:
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc))


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def calculator_page(request: Request):
    return templates.TemplateResponse(request, "index.html")


@app.get("/register", response_class=HTMLResponse, include_in_schema=False)
def register_page(request: Request):
    return templates.TemplateResponse(request, "register.html")


@app.get("/login", response_class=HTMLResponse, include_in_schema=False)
def login_page(request: Request):
    return templates.TemplateResponse(request, "login.html")


@app.get("/my-calculations", response_class=HTMLResponse, include_in_schema=False)
def my_calculations_page(request: Request):
    """Front end for the BREAD routes. The page itself is public; it reads
    the stored login token and asks the API for the user's calculations."""
    return templates.TemplateResponse(request, "my_calculations.html")


@app.get("/profile", response_class=HTMLResponse, include_in_schema=False)
def profile_page(request: Request):
    """Change username, email or password. Public page; uses the stored token."""
    return templates.TemplateResponse(request, "profile.html")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


# ----- Calculations ------------------------------------------------------


@app.post("/calculate", response_model=CalculationResult)
def calculate(calc_in: CalculationBase):
    """Work out a result without saving it (used by the calculator page)."""
    try:
        calculation = Calculation.create(calc_in.type, calc_in.a, calc_in.b)
    except CalculationError as exc:
        raise calculation_error(exc) from exc
    return CalculationResult(
        a=calculation.a, b=calculation.b, type=calc_in.type, result=calculation.result
    )


@app.post(
    "/calculations",
    response_model=CalculationRead,
    status_code=status.HTTP_201_CREATED,
    responses=error_responses(401),
)
def add_calculation(
    calc_in: CalculationBase,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Add: save a new calculation for the logged-in user.

    The body is ``{"a", "b", "type"}``. The owner is always the user in the
    token; a ``user_id`` in the body is ignored, so nobody can save a
    calculation under someone else's account.
    """
    try:
        return create_calculation(
            db, CalculationCreate(**calc_in.model_dump(), user_id=current_user.id)
        )
    except CalculationError as exc:
        raise calculation_error(exc) from exc


@app.get(
    "/calculations",
    response_model=list[CalculationRead],
    responses=error_responses(401),
)
def browse_calculations(
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    """Browse: every calculation of the logged-in user, oldest first."""
    return list_calculations(db, current_user.id)


# Declared before /calculations/{calculation_id}: otherwise "stats" would be
# taken as a calculation id (and rejected as not a UUID).
@app.get(
    "/calculations/stats",
    response_model=CalculationStats,
    responses=error_responses(401),
)
def read_calculation_stats(
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    """Report/History: a summary of the logged-in user's calculations.

    Total, count per type (0 for unused types), most-used type, average a, b
    and result, and when the first and last calculations were made.
    """
    return calculation_stats(db, current_user.id)


@app.get(
    "/calculations/stats/daily",
    response_model=DailyStats,
    responses=error_responses(401),
)
def read_daily_stats(
    days: Annotated[
        int, Query(ge=1, le=DAILY_STATS_MAX_DAYS, description="How many days, ending today")
    ] = 30,
    tz: Annotated[
        TimeZoneName,
        Query(min_length=1, max_length=64, description='IANA time zone, e.g. "America/New_York"'),
    ] = "UTC",
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Report/History chart data: the logged-in user's calculations per day.

    One entry for each of the last ``days`` days (today included), oldest
    first, with 0 for days without calculations. Days are counted in time zone
    ``tz``; an unknown zone or ``days`` outside 1-366 gives 422.
    """
    return daily_stats(db, current_user.id, days, tz)


def find_own_calculation(calculation_id: UUID, user: User, db: Session) -> Calculation:
    """The calculation if it exists AND belongs to ``user``, otherwise 404."""
    calculation = get_calculation(db, calculation_id)
    if calculation is None or calculation.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Calculation not found")
    return calculation


@app.get(
    "/calculations/{calculation_id}",
    response_model=CalculationRead,
    responses=error_responses(401, 404),
)
def read_calculation(
    calculation_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Read: one of the logged-in user's calculations."""
    return find_own_calculation(calculation_id, current_user, db)


@app.patch(
    "/calculations/{calculation_id}",
    response_model=CalculationRead,
    responses=error_responses(401, 404),
)
def edit_calculation(
    calculation_id: UUID,
    changes: CalculationUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Edit: change ``a`` and/or ``b``; the result is recomputed and saved."""
    calculation = find_own_calculation(calculation_id, current_user, db)
    try:
        return update_calculation(db, calculation, changes)
    except CalculationError as exc:
        raise calculation_error(exc) from exc


@app.delete(
    "/calculations/{calculation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=error_responses(401, 404),
)
def remove_calculation(
    calculation_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Delete: answers 204 with no body, or 404 if it doesn't exist or isn't yours."""
    delete_calculation(db, find_own_calculation(calculation_id, current_user, db))


# ----- Register and log in (used by register.html and login.html) --------


def issue_token(user: User) -> Token:
    """A signed JWT for ``user``, plus who it belongs to."""
    return Token(
        access_token=create_access_token(user.id, version=user.token_version),
        expires_in=get_settings().access_token_expire_minutes * 60,
        user=UserRead.model_validate(user),
    )


def invalid_credentials(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


@app.post(
    "/register",
    response_model=Token,
    status_code=status.HTTP_201_CREATED,
    responses={**BAD_REQUEST_DOC, **error_responses(409, 429)},
)
def register(form: RegisterRequest, request: Request, db: Session = Depends(get_db)):
    """Create an account from an email and password and log it in straight away.

    Bad input (invalid email, weak password, passwords that don't match) gives
    400, an email or username that is already registered gives 409, and
    success gives 201 with a JWT. The password is stored only as a bcrypt hash.
    Too many new accounts from one address give 429.
    """
    rate_limit.check_and_record_registration(request)
    user_in = UserCreate(
        username=form.username or username_from_email(db, form.email),
        email=form.email,
        password=form.password,
    )
    try:
        user = create_user(db, user_in)
    except DuplicateUserError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return issue_token(user)


@app.post(
    "/login",
    response_model=Token,
    responses={**BAD_REQUEST_DOC, **error_responses(401, 429)},
)
def login(form: LoginRequest, request: Request, db: Session = Depends(get_db)):
    """Valid email (or username) and password: 200 with a JWT. Otherwise 401.

    After 5 failed attempts for one account (or 20 for one IP address) within
    5 minutes, every attempt gets 429 until the window has passed.
    """
    rate_limit.check_login_allowed(request, form.email)
    user = authenticate_user(db, form.email, form.password)
    if user is None:
        rate_limit.record_login_failure(request, form.email)
        raise invalid_credentials("Invalid email or password")
    rate_limit.record_login_success(request, form.email)
    return issue_token(user)


# ----- Users -------------------------------------------------------------


@app.post(
    "/users/register",
    response_model=UserRead,
    status_code=status.HTTP_201_CREATED,
    responses=error_responses(409, 429),
)
def register_user(user_in: UserCreate, request: Request, db: Session = Depends(get_db)):
    """Create an account. The password is stored only as a bcrypt hash."""
    rate_limit.check_and_record_registration(request)
    try:
        return create_user(db, user_in)
    except DuplicateUserError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@app.post("/users/login", response_model=Token, responses=error_responses(401, 429))
def login_user(credentials: UserLogin, request: Request, db: Session = Depends(get_db)):
    """Check the password against the stored hash and return a bearer token.

    ``username`` may be the username or the email. The same 401 is returned
    for an unknown user and a wrong password, so the answer doesn't reveal
    which accounts exist.
    """
    rate_limit.check_login_allowed(request, credentials.username)
    user = authenticate_user(db, credentials.username, credentials.password)
    if user is None:
        rate_limit.record_login_failure(request, credentials.username)
        raise invalid_credentials("Invalid username or password")
    rate_limit.record_login_success(request, credentials.username)
    return issue_token(user)


# Declared before /users/{user_id}, otherwise "me" would be read as a user id.
@app.get("/users/me", response_model=UserRead, responses=error_responses(401))
def read_current_user(current_user: User = Depends(get_current_user)):
    """The logged-in user (needs ``Authorization: Bearer <token>``)."""
    return current_user


@app.patch(
    "/users/me",
    response_model=UserRead,
    responses=error_responses(401, 409),
)
def update_current_user(
    changes: ProfileUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Profile: change the logged-in user's username and/or email.

    Both are stored lowercase. A name or email that another account already
    uses gives 409. The login token stays valid (it identifies the user by id).
    """
    try:
        return update_profile(db, current_user, changes)
    except DuplicateUserError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@app.post(
    "/users/me/password",
    response_model=Message,
    responses=error_responses(400, 401, 429),
)
def change_current_user_password(
    form: PasswordChange,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Change the password. Needs the current password (400 if it's wrong).

    The new password is stored as a bcrypt hash. Afterwards EVERY existing
    login token, including the one used for this request, is rejected with
    401, so the user must log in again with the new password. After 5 wrong
    current passwords within 5 minutes, the route answers 429 for a while.
    """
    rate_limit.check_password_change_allowed(current_user.id)
    try:
        change_password(db, current_user, form.current_password, form.new_password)
    except WrongPasswordError as exc:
        rate_limit.record_password_change_failure(current_user.id)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return Message(detail="Password changed. Please log in again with your new password.")


@app.get("/users/{user_id}", response_model=UserRead, responses=error_responses(404))
def read_user(user_id: UUID, db: Session = Depends(get_db)):
    user = get_user(db, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return user


@app.get(
    "/users/{user_id}/calculations",
    response_model=UserCalculations,
    responses=error_responses(401, 404),
)
def read_user_calculations(
    user_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """A user's profile with all their calculations. Needs a login, and you
    can only see your own: any other user id answers 404, like an unknown one."""
    user = get_user_with_calculations(db, user_id) if user_id == current_user.id else None
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return user
