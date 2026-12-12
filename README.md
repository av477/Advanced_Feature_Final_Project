# Advanced_Feature_Final_Project

The IS 601 final project: a FastAPI calculator app with user accounts (JWT
login) and complete **BREAD** (Browse, Read, Edit, Add, Delete) operations for
saved calculations. Each user can only see and change their own calculations.
The final project adds **three advanced features**, each across the database,
API, front end and tests:

1. **Additional calculation types:** Power (a ^ b) and Modulus (a mod b).
2. **User profile and password change:** a Profile page to update your
   username/email and change your password (old logins stop working).
3. **Report/History:** a Summary panel with your usage statistics (total
   calculations, count per operation, averages, most used, last calculation).

Beyond the requirements it also has **charts** of your activity, **rate
limiting** against password guessing, and strict **security headers** (a
Content-Security-Policy with per-request nonces). See
[Beyond the requirements](#beyond-the-requirements-charts-and-security).

Data is stored in PostgreSQL,
the front end is plain HTML and JavaScript, and the project is tested with
pytest (unit and integration) and Playwright (browser end-to-end tests).

- **GitHub repository:** https://github.com/av477/Advanced_Feature_Final_Project
- **Docker Hub repository:** [av477/advanced-feature_final_project](https://hub.docker.com/r/av477/advanced-feature_final_project)
- **Reflection:** [REFLECTION.md](REFLECTION.md)

---

## Contents

1. [Features](#features)
2. [Advanced feature 1: Power and Modulus](#advanced-feature-1-power-and-modulus)
3. [Advanced feature 2: User profile and password change](#advanced-feature-2-user-profile-and-password-change)
4. [Advanced feature 3: Report/History (usage statistics)](#advanced-feature-3-reporthistory-usage-statistics)
5. [Beyond the requirements: charts and security](#beyond-the-requirements-charts-and-security)
6. [Tech stack](#tech-stack)
7. [Project structure](#project-structure)
8. [Run the app with Docker (recommended)](#run-the-app-with-docker-recommended)
9. [Run the app without Docker](#run-the-app-without-docker)
10. [Database migrations (Alembic)](#database-migrations-alembic)
11. [Using the app](#using-the-app)
12. [API reference](#api-reference)
13. [Running the tests](#running-the-tests)
14. [CI/CD with GitHub Actions and Docker Hub](#cicd-with-github-actions-and-docker-hub)
15. [Troubleshooting](#troubleshooting)

---

## Features

- **Register and log in** with an email and password. Passwords are stored only
  as bcrypt hashes. A successful login returns a JWT access token (valid for 30
  minutes by default).
- **BREAD for calculations**, all protected by the login token:
  | Operation | Method and path | What it does |
  |---|---|---|
  | Browse | `GET /calculations` | Lists the logged-in user's calculations, oldest first |
  | Read | `GET /calculations/{id}` | Returns one calculation |
  | Edit | `PATCH /calculations/{id}` | Changes `a` and/or `b`; the result is recalculated |
  | Add | `POST /calculations` | Saves a new calculation (`a`, `b`, `type`) |
  | Delete | `DELETE /calculations/{id}` | Removes a calculation |
- **Privacy:** requests without a valid token get **401**. Asking for another
  user's calculation gets **404**, exactly like an id that doesn't exist, so the
  API never reveals which ids belong to someone else.
- **Operations:** Add, Sub, Multiply, Divide, and (new in the final project)
  Power and Modulus. Dividing by zero and results too large to store are
  rejected.
- **Front end** with forms for every BREAD operation and client-side
  validation (numbers required, numeric checks, no division by zero, valid
  operation types). The server checks everything again.
- **Profile page** (new): change your username and/or email, or your password.
- **Summary panel** (new) on My calculations: your usage statistics, refreshed
  after every Add, Edit and Delete, with **charts** per operation and per day.
- **Rate limiting** (new): 5 failed logins per account (20 per IP address)
  within 5 minutes, 5 wrong current passwords on the password form, and 10
  new accounts per IP address per hour; then **429 Too Many Requests**.
- **Security headers** (new): a strict Content-Security-Policy, no framing,
  no MIME sniffing, no referrer, and no caching of login answers.

## Advanced feature 1: Power and Modulus

The **"Additional Calculation Type"** option: two new operations.

| Type | Meaning | Examples | Rejected (HTTP 422) |
|---|---|---|---|
| `Power` | a raised to the power b (`a ^ b`) | `2 ^ 10 = 1024`, `9 ^ 0.5 = 3`, `2 ^ -2 = 0.25`, `(-2) ^ 3 = -8` | 0 to a negative power; a negative number to a fractional power (not a real number); results too large to store (e.g. `10 ^ 400`) |
| `Modulus` | the remainder of a ÷ b (`a mod b`) | `17 mod 5 = 2`, `5.5 mod 2 = 1.5`, `-7 mod 3 = 2` | b = 0 |

Modulus uses Python's `%`, so the result always has the **same sign as b**
(`-7 mod 3 = 2`, `7 mod -3 = -2`).

**What changed, layer by layer**

| Layer | Change |
|---|---|
| Types | `CalculationType` has `POWER` and `MODULUS` (`app/calculations/types.py`) |
| Models | New `Power` and `Modulus` SQLAlchemy subclasses in the same single-table-inheritance hierarchy, each with its own `_apply` math and error rules (`app/models/calculation.py`) |
| Database | Migration `0002_add_power_and_modulus_types.py` widens the CHECK constraints: the `type` column now allows `Power` and `Modulus`, and `b = 0` is refused for `Modulus` as well as `Divide`. Its downgrade restores the old constraints. |
| Schemas | Pydantic accepts the new types in any letter case and rejects `b = 0` for Modulus (`app/schemas/calculation.py`) |
| Routes | No new routes needed: every BREAD route and `/calculate` works with the new types through the factory and subclasses |
| Front end | Both pages list *Power (a ^ b)* and *Modulus (a mod b)*; My calculations shows them as `2 ^ 10` and `17 mod 5` and checks the new rules before sending anything |
| Tests | `tests/unit/test_power_modulus.py` (logic), `tests/integration/test_power_modulus.py` (routes, stored rows, database constraints, migration), `tests/e2e/test_power_modulus_pages.py` (browser flows) |

**Try it with curl** (after logging in as shown in [Try it with curl](#try-it-with-curl)):

```bash
curl -s -X POST http://localhost:8000/calculations \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"a": 2, "b": 10, "type": "Power"}'      # result 1024

curl -s -X POST http://localhost:8000/calculations \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"a": 17, "b": 5, "type": "Modulus"}'    # result 2
```

## Advanced feature 2: User profile and password change

Open **Profile** in the navigation bar (http://localhost:8000/profile).

- **Update profile:** change your username, your email, or both. Values are
  saved in lowercase. Only the fields you changed are sent. A username or email
  that someone else already has is refused with **409** ("Username or email
  already registered"). The "Logged in as" bar updates straight away.
- **Change password:** enter your current password, the new one and the new one
  again. The new password must follow the registration rules (8+ characters,
  an uppercase letter, a lowercase letter and a digit) and differ from the
  current one. A wrong current password gives **400** ("Current password is
  incorrect") and changes nothing.
- **Security:** the new password is stored only as a **bcrypt hash**. After a
  change, **every token issued before it stops working** (on every device),
  including the one in your browser. The page logs you out and links to the
  login page, where only the new password works.

**How old tokens are switched off:** each user has a `token_version` number
(new column, migration `0003_add_user_token_version.py`). Every token carries
the version it was issued with (a `ver` claim). Changing the password adds 1
to the user's version, so `get_current_user` rejects older tokens with **401**
"Your password was changed. Please log in again." No list of blocked tokens is
needed.

| Layer | Change |
|---|---|
| Model / database | `users.token_version` (integer, default 0), migration `0003` |
| Tokens | `create_access_token(..., version=...)` adds `ver`; `read_access_token` returns (user id, version); `get_current_user` compares it (`app/auth/tokens.py`) |
| Schemas | `ProfileUpdate` (username and/or email, lowercased, no other fields), `PasswordChange` (strength, confirm, must differ), `Message` (`app/schemas/user.py`) |
| Logic | `update_profile` and `change_password` with `WrongPasswordError` (`app/operations/users.py`) |
| Routes | `PATCH /users/me`, `POST /users/me/password`, page `GET /profile` (`app/main.py`) |
| Front end | `app/templates/profile.html`, with client-side checks that mirror the server |
| Tests | `tests/unit/test_profile_and_stats.py`, `tests/integration/test_profile_and_stats.py`, `tests/e2e/test_profile_and_stats_pages.py` |

```bash
# Change username/email
curl -s -X PATCH http://localhost:8000/users/me \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"username": "alice2", "email": "alice2@example.com"}'

# Change password (then log in again: the old $TOKEN now gets 401)
curl -s -X POST http://localhost:8000/users/me/password \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"current_password": "Secret123", "new_password": "Better456", "confirm_password": "Better456"}'
```

## Advanced feature 3: Report/History (usage statistics)

**My calculations** has a **Summary** panel above the details:

| Tile | Meaning |
|---|---|
| Total | how many calculations you have saved |
| Most used | the operation you use most (a tie goes to the one listed first: Add, Sub, Multiply, Divide, Power, Modulus) |
| Average a / Average b / Average result | the averages over all your calculations (shown with up to 4 decimals) |
| Last calculation | when you last added one |

Below the tiles, a list shows the **count for every operation** (zeros
included). The panel is refreshed after every Add, Edit and Delete. With no
calculations it shows 0 and "—".

The numbers come from `GET /calculations/stats`, which only counts **your own**
calculations. PostgreSQL works them out in **one `GROUP BY` query**; the sums
are taken as `NUMERIC`, so even values near the float limit (~1e308) can't
overflow. A small pure function, `summarize()`, turns the per-type rows into
the report, so the logic can be unit-tested without a database.

```bash
curl -s http://localhost:8000/calculations/stats -H "Authorization: Bearer $TOKEN"
```

```json
{
  "total": 3,
  "by_type": {"Add": 2, "Sub": 1, "Multiply": 0, "Divide": 0, "Power": 0, "Modulus": 0},
  "most_used_type": "Add",
  "average_a": 6.0,
  "average_b": 3.0,
  "average_result": 6.333333333333333,
  "first_calculation_at": "2026-12-06T05:17:39.123Z",
  "last_calculation_at": "2026-12-06T05:20:02.456Z"
}
```

| Layer | Change |
|---|---|
| Schema | `CalculationStats` (`app/schemas/calculation.py`) |
| Logic | `calculation_stats` (query) and `summarize` (pure) in `app/operations/stats.py` |
| Route | `GET /calculations/stats`, declared before `/calculations/{calculation_id}` so "stats" isn't read as an id |
| Front end | Summary panel in `app/templates/my_calculations.html` |

## Beyond the requirements: charts and security

Two additions on top of the required features, each with unit, integration
and Playwright tests.

### Charts on the Summary panel

Below the Summary tiles, **My calculations** draws two charts:

- **Per operation:** a horizontal bar for each operation, scaled to the most
  used one, with the count next to it.
- **Per day:** one bar per day for the last **7, 30 or 90 days** (a dropdown),
  with a line such as "12 calculations in the last 30 days; busiest day Dec 9 (5)".

Hovering over a bar shows a tooltip ("Tue, Dec 9: 5 calculations"), and each
chart has a text description for screen readers. Both charts refresh after
every Add, Edit and Delete.

The charts are drawn as **plain SVG with a few lines of JavaScript**, not a
chart library: nothing is loaded from another site, so the strict
Content-Security-Policy below can stay strict.

The per-day numbers come from a new route:

```bash
curl -s "http://localhost:8000/calculations/stats/daily?days=7&tz=America/New_York" \
  -H "Authorization: Bearer $TOKEN"
```

```json
{
  "days": 7,
  "timezone": "America/New_York",
  "total": 4,
  "daily": [
    {"day": "2026-12-06", "count": 1},
    {"day": "2026-12-07", "count": 0},
    ...
    {"day": "2026-12-12", "count": 2}
  ]
}
```

| Parameter | Default | Rules |
|---|---|---|
| `days` | 30 | 1 to 366; every day is listed, with 0 for days without calculations |
| `tz` | `UTC` | an IANA time zone name such as `Europe/Paris`; days start at midnight **in that zone** (the page sends the browser's zone) |

An unknown time zone or `days` outside 1-366 gives **422**; without a token, **401**.

| Layer | Change |
|---|---|
| Schemas | `DailyStats`, `DailyCount`, `TimeZoneName` (`app/schemas/calculation.py`) |
| Logic | `daily_query`, `daily_stats` and the pure `fill_days` in `app/operations/stats.py` |
| Route | `GET /calculations/stats/daily` |
| Front end | `renderTypeChart` / `renderDailyChart` in `app/templates/my_calculations.html` |

### Rate limiting

Stops password guessing and mass sign-ups (`app/auth/rate_limit.py`):

| What | Limit | Counted per |
|---|---|---|
| Failed logins (`POST /login`, `POST /users/login`) | 5 in 5 minutes | IP address + account |
| Failed logins, all accounts together | 20 in 5 minutes | IP address |
| Wrong current password (`POST /users/me/password`) | 5 in 5 minutes | user |
| New accounts (`POST /register`, `POST /users/register`) | 10 per hour | IP address |

Above a limit the route answers **429 Too Many Requests** with a
`Retry-After` header (seconds) and a message the pages show, for example
"Too many failed login attempts. Please try again in 5 minutes." While an
account is blocked, even the right password is refused, which is what makes
guessing useless.

- **Only failures count**, so someone who types their password correctly is
  never slowed down, and a successful login clears the account's failures.
- It is a **sliding window**: each failure stops counting exactly 5 minutes
  after it happened.
- The IP address is the direct connection's address. The `X-Forwarded-For`
  header is ignored on purpose: anyone can write any value into it.
- The counters are kept **in memory**, which suits this app (one uvicorn
  process). Several processes or servers would need a shared store such as Redis.

The limits can be changed with environment variables: `LOGIN_MAX_FAILURES`,
`LOGIN_MAX_FAILURES_PER_IP`, `LOGIN_FAILURE_WINDOW_SECONDS`,
`REGISTER_MAX_PER_IP` and `REGISTER_WINDOW_SECONDS`.

### Security headers

Every response gets these headers (`app/security_headers.py`):

| Header | Value | Protects against |
|---|---|---|
| `Content-Security-Policy` | `default-src 'self'; script-src 'self' 'nonce-…'; style-src 'self' 'nonce-…'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; …` | cross-site scripting (XSS) |
| `X-Frame-Options` | `DENY` | clickjacking (showing the app inside another site) |
| `X-Content-Type-Options` | `nosniff` | the browser guessing a file is a script |
| `Referrer-Policy` | `no-referrer` | leaking our URLs to other sites |
| `Permissions-Policy` | `camera=(), microphone=(), geolocation=(), payment=()` | features the app never needs |
| `Cross-Origin-Opener-Policy` | `same-origin` | other windows getting a handle on ours |
| `Cache-Control` | `no-store` (login, register and `/users` routes only) | tokens and personal data left in caches |
| `Strict-Transport-Security` | only when `HSTS=true` (serve over HTTPS first) | downgrade to plain HTTP |

**How the CSP works:** for every request the server makes a new random
*nonce* and writes it both into the header and into each of the page's own
`<script nonce="…">` and `<style nonce="…">` tags. The browser runs only
scripts carrying that nonce. A script injected by an attacker can't know it,
so it is blocked; a Playwright test proves this by injecting one. The pages
use no inline `onclick=""` handlers or `style=""` attributes, which the policy
would also block (a unit test checks every page for them). FastAPI's `/docs`
and `/redoc` load their code from a CDN, so they get every header except the CSP.

## Tech stack

| Part | Technology |
|---|---|
| Web framework | FastAPI, Uvicorn |
| Validation | Pydantic v2 |
| Database | PostgreSQL 17, SQLAlchemy 2, Alembic migrations |
| Auth | bcrypt password hashing, JWT (PyJWT, HS256) |
| Front end | Jinja2 templates, HTML, CSS, vanilla JavaScript |
| Tests | pytest, pytest-cov, Playwright (Chromium) |
| Delivery | Docker, Docker Compose, GitHub Actions, Trivy, Docker Hub |

## Project structure

```
app/
  main.py                  # routes: pages, auth, users, BREAD calculations
  config.py                # settings read from environment variables / .env
  database.py              # engine, sessions, declarative base
  auth/                    # password hashing, JWT tokens, rate limiting
  security_headers.py      # CSP (with per-request nonce) and other security headers
  models/                  # SQLAlchemy models (User, Calculation + subclasses)
  schemas/                 # Pydantic request/response schemas
  operations/              # database operations for users and calculations
  templates/               # base, calculator, my_calculations, profile, register, login pages
alembic/                   # migrations (0002 Power and Modulus, 0003 users.token_version)
tests/
  unit/                    # no database needed
  integration/             # run against a real PostgreSQL database
  e2e/                     # Playwright browser tests against the running app
Dockerfile
docker-compose.yml
requirements.txt           # app + unit/integration test dependencies
requirements-e2e.txt       # adds Playwright for the browser tests
.github/workflows/ci-cd.yml
```

---

## Run the app with Docker (recommended)

**You need:** [Docker Desktop](https://www.docker.com/products/docker-desktop/)
installed and running.

1. Clone the repository and go into the folder:
   ```bash
   git clone https://github.com/av477/Advanced_Feature_Final_Project.git
   cd Advanced_Feature_Final_Project
   ```
2. Build and start everything:
   ```bash
   docker compose up -d --build
   ```
   This starts three services:
   - `db`: PostgreSQL on port **5432**
   - `migrate`: runs `alembic upgrade head` to create the tables, then exits
   - `api`: the app on port **8000**
3. Open the app in your browser: **http://localhost:8000**
4. Check that it's healthy (optional):
   ```bash
   curl http://localhost:8000/health
   # {"status":"ok"}
   ```

**Useful commands**

```bash
docker compose ps              # what's running
docker compose logs -f api     # follow the app's logs
docker compose down            # stop everything (keeps the data)
docker compose down -v         # stop everything and delete the database data
```

**Ports already in use?** Pick other ones:

```bash
# macOS / Linux
DB_PORT=5434 API_PORT=8001 docker compose up -d --build
```
```powershell
# Windows PowerShell
$env:DB_PORT=5434; $env:API_PORT=8001; docker compose up -d --build
```

**Login token secret:** for anything beyond local testing, set your own
`JWT_SECRET_KEY` before starting (see the next section for how to generate one).

---

## Run the app without Docker

**You need:** Python 3.12 or newer, and a PostgreSQL server you can reach
(the easiest way is to start only the database with Docker:
`docker compose up -d db`).

1. Create and activate a virtual environment:
   ```bash
   python -m venv .venv
   # macOS / Linux
   source .venv/bin/activate
   # Windows PowerShell
   .venv\Scripts\Activate.ps1
   ```
2. Install the dependencies:
   ```bash
   pip install -r requirements.txt
   ```
3. Create your settings file by copying the example:
   ```bash
   cp .env.example .env          # Windows: copy .env.example .env
   ```
   Then edit `.env`:
   | Variable | Meaning | Example |
   |---|---|---|
   | `DATABASE_URL` | PostgreSQL connection | `postgresql+psycopg2://appuser:apppassword@localhost:5432/secure_users` |
   | `JWT_SECRET_KEY` | Signs login tokens; use a long random value | generate with `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
   | `ACCESS_TOKEN_EXPIRE_MINUTES` | How long a login lasts | `30` |
4. Create the tables:
   ```bash
   alembic upgrade head
   ```
5. Start the app:
   ```bash
   uvicorn app.main:app --reload
   ```
6. Open **http://localhost:8000**

---

## Database migrations (Alembic)

The database schema is managed only by Alembic migrations in `alembic/versions/`.
The app never creates tables itself.

| Revision | File | What it changes |
|---|---|---|
| `0001` | `0001_create_users_and_calculations_tables.py` | Creates the `users` and `calculations` tables |
| `0002` | `0002_add_power_and_modulus_types.py` | Allows the `Power` and `Modulus` types; refuses `b = 0` for `Modulus` |
| `0003` | `0003_add_user_token_version.py` | Adds `users.token_version` (logs out old sessions after a password change) |

**With Docker:** nothing to do. The `migrate` service (and the `api` container
at startup) runs `alembic upgrade head` automatically. To run it by hand:

```bash
docker compose run --rm migrate                      # upgrade to the latest revision
docker compose run --rm migrate alembic current      # show the database's revision
```

**Without Docker:** activate the virtual environment, make sure `DATABASE_URL`
points to your database (in `.env` or the environment), then run the commands
from the project folder:

```bash
alembic upgrade head        # apply every migration not yet applied (run after each git pull)
alembic current             # which revision the database is at
alembic history             # list all migrations
alembic downgrade -1        # undo the last migration
alembic downgrade 0001      # go back to a specific revision
alembic check               # fails if the models have changes with no migration
```

> Downgrading below `0002` deletes all `Power` and `Modulus` calculations,
> because the old schema doesn't allow them.

**Upgrading an existing database:** if you ran an earlier version of this
project, run `alembic upgrade head` once. It applies the newer migrations to
your existing data; nothing is lost.

**Adding a new migration** after changing a model in `app/models/`:

```bash
alembic revision --autogenerate -m "describe the change"
# review the new file in alembic/versions/, then:
alembic upgrade head
```

---

## Using the app

| Page | URL | What it's for |
|---|---|---|
| Calculator | http://localhost:8000/ | Quick calculation, nothing is saved |
| My calculations | http://localhost:8000/my-calculations | All BREAD operations on your saved calculations, plus the Summary panel |
| Profile | http://localhost:8000/profile | Update username/email, change password |
| Register | http://localhost:8000/register | Create an account |
| Log in | http://localhost:8000/login | Log in to an existing account |
| API docs (Swagger) | http://localhost:8000/docs | Try every API route in the browser |
| API docs (ReDoc) | http://localhost:8000/redoc | Read-only API reference |

**A typical session**

1. Go to **Register** and create an account (password: at least 8 characters
   with an uppercase letter, a lowercase letter and a digit). You are logged in
   straight away; the token is kept in the browser's `localStorage`.
2. Open **My calculations**.
3. **Add:** enter two numbers, choose an operation and press **Add**.
4. **Browse:** your saved calculations appear in the table.
5. **Read:** press **View** to see all details of one calculation.
6. **Edit:** press **Edit**, change `a` and/or `b`, then **Save changes**.
   (The operation itself can't be changed.)
7. **Delete:** press **Delete** and confirm.
8. Watch the **Summary** panel change after each step.
9. Open **Profile** to change your username, email or password. After a
   password change, log in again with the new password.
10. Press **Log out** in the green bar to forget the token.

**Client-side validation on My calculations** (nothing is sent until it passes):

- both numbers are required
- numbers must be plain decimals such as `10`, `-2.5`, `.5` or `1e3`
  (text such as `abc` or `1,5` is rejected)
- dividing by zero is rejected (Divide and Modulus)
- Power: 0 can't be raised to a negative power, and a negative number only to a
  whole-number power
- the operation must be Add, Sub, Multiply, Divide, Power or Modulus
- when editing, at least one number must be changed

If your login expires while the page is open, the page tells you so, hides
your data and asks you to log in again.

---

## API reference

All calculation routes need the header `Authorization: Bearer <access_token>`.

### Authentication

| Method | Path | Body | Success |
|---|---|---|---|
| POST | `/register` | `{"email", "password", "confirm_password"?, "username"?}` | 201 + token; 429 after 10 sign-ups per IP per hour |
| POST | `/login` | `{"email", "password"}` (email or username) | 200 + token; 429 after 5 failures per account in 5 minutes |
| GET | `/users/me` | needs token | 200, the logged-in user |
| PATCH | `/users/me` | `{"username"?, "email"?}` (at least one), needs token | 200, the updated user; 401, 409, 422 |
| POST | `/users/me/password` | `{"current_password", "new_password", "confirm_password"?}`, needs token | 200 `{"detail": "..."}`; 400 wrong current password, 401, 422; 429 after 5 wrong current passwords |

The token response looks like:

```json
{
  "access_token": "<jwt>",
  "token_type": "bearer",
  "expires_in": 1800,
  "user": {"id": "...", "username": "alice", "email": "alice@example.com", "created_at": "..."}
}
```

### Calculations (BREAD)

| Method | Path | Body | Success | Errors |
|---|---|---|---|---|
| GET | `/calculations` | – | 200, list | 401 |
| GET | `/calculations/stats` | – | 200, your usage statistics | 401 |
| GET | `/calculations/stats/daily` | query `days` (1-366, default 30), `tz` (default `UTC`) | 200, your calculations per day | 401, 422 |
| GET | `/calculations/{id}` | – | 200 | 401, 404, 422 (bad id) |
| PATCH | `/calculations/{id}` | `{"a"?, "b"?}` (at least one) | 200 | 401, 404, 422 |
| POST | `/calculations` | `{"a", "b", "type"}` | 201 | 401, 422 |
| DELETE | `/calculations/{id}` | – | 204, no body | 401, 404, 422 (bad id) |
| GET | `/users/{id}/calculations` | – (only your own id) | 200 | 401, 404 |
| POST | `/calculate` | `{"a", "b", "type"}` (no login, nothing saved) | 200 | 422 |

`type` is one of `Add`, `Sub`, `Multiply`, `Divide`, `Power`, `Modulus` (any
letter case). A
`user_id` sent in the body of `POST /calculations` is ignored: the owner is
always the logged-in user.

A saved calculation looks like:

```json
{
  "id": "6f1c...",
  "user_id": "a2b4...",
  "type": "Divide",
  "a": 8.0,
  "b": 2.0,
  "result": 4.0,
  "created_at": "2026-12-06T05:17:39.123Z",
  "updated_at": "2026-12-06T05:17:39.123Z"
}
```

### Try it with curl

```bash
# 1. Register and keep the token
TOKEN=$(curl -s -X POST http://localhost:8000/register \
  -H "Content-Type: application/json" \
  -d '{"email":"alice@example.com","password":"Secret123"}' | python -c "import sys,json; print(json.load(sys.stdin)['access_token'])")

# 2. Add
curl -s -X POST http://localhost:8000/calculations \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"a": 8, "b": 2, "type": "Divide"}'

# 3. Browse
curl -s http://localhost:8000/calculations -H "Authorization: Bearer $TOKEN"

# 4. Read / Edit / Delete (replace <id> with an id from the list)
curl -s http://localhost:8000/calculations/<id> -H "Authorization: Bearer $TOKEN"
curl -s -X PATCH http://localhost:8000/calculations/<id> \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{"a": 20}'
curl -s -X DELETE http://localhost:8000/calculations/<id> -H "Authorization: Bearer $TOKEN"
```

---

## Running the tests

The tests use their own database and **delete all tables in it**, so never
point them at a database with data you want to keep. The commands below start a
separate throwaway PostgreSQL container on port 5544.

1. Install the test dependencies and the Playwright browser:
   ```bash
   pip install -r requirements-e2e.txt
   playwright install chromium
   ```
2. Start a throwaway test database:
   ```bash
   docker run -d --rm --name bread-test-db \
     -e POSTGRES_USER=ci_user -e POSTGRES_PASSWORD=ci_password -e POSTGRES_DB=ci_users \
     -p 5544:5432 postgres:17
   ```
3. Point the tests at it:
   ```bash
   # macOS / Linux
   export DATABASE_URL=postgresql+psycopg2://ci_user:ci_password@localhost:5544/ci_users
   export JWT_SECRET_KEY=test-only-secret-key-that-is-long-enough-0123456789
   ```
   ```powershell
   # Windows PowerShell
   $env:DATABASE_URL="postgresql+psycopg2://ci_user:ci_password@localhost:5544/ci_users"
   $env:JWT_SECRET_KEY="test-only-secret-key-that-is-long-enough-0123456789"
   ```
4. Run the suites:
   ```bash
   pytest tests/unit -m unit                 # fast, no database
   pytest tests/integration -m integration   # API and database
   pytest tests/e2e -m e2e                   # Playwright browser tests
   ```
   With coverage:
   ```bash
   pytest tests/unit tests/integration --cov=app --cov-report=term-missing
   ```
   Watch the browser tests run:
   ```bash
   pytest tests/e2e -m e2e --headed --slowmo 300
   ```
5. Remove the test database when done:
   ```bash
   docker stop bread-test-db
   ```

### What the tests cover

| Suite | Highlights |
|---|---|
| **Unit** (`tests/unit`) | Pydantic schemas, calculation models and factory, password hashing, JWT tokens (including the token version), `summarize()` for the report, the profile/password schemas, the OpenAPI document (which routes need a token, which errors are documented). Beyond the requirements: `fill_days()` and time zone checks for the charts, the rate limiter with a fake clock (sliding window, reset, pruning), and the security headers and CSP nonce on every page |
| **Integration** (`tests/integration`) | Every route against real PostgreSQL: success cases, 401 without or with a bad/expired token, 404 for other users' calculations, invalid input (422), rows checked directly in the database. For the new features: profile changes saved (409 on a taken name/email), the password hash replaced, old tokens rejected after a password change, re-login only with the new password, stats per user that follow add/edit/delete, huge values, migration `0003`. Beyond the requirements: per-day counts by time zone and window, and every rate limit (including the block ending when the window passes) |
| **End-to-end** (`tests/e2e`) | Playwright drives Chromium through the real app |

**Playwright scenarios for My calculations** (`tests/e2e/test_calculations_page.py`):

- **Positive:** add each operation, browse only your own calculations (oldest
  first), view details, edit and see the recalculated result, cancel an edit,
  delete after confirming, cancel a delete, and a full Add → Browse → Read →
  Edit → Delete cycle that survives a page reload.
- **Negative, invalid input:** empty fields, non-numeric text, `1e999`,
  divide by zero, an operation that doesn't exist, unchanged edit. Each check
  confirms that no request reached the server.
- **Negative, unauthorized access:** logged-out visitor, invalid token, token
  that stops working mid-session, log out, API calls without a token (401),
  another user's calculation (404) and never shown on the page.
- **Negative, error responses:** "Result is too large to store" on add and
  edit, "Calculation not found" when a calculation was deleted in another tab.

**Playwright scenarios for the Profile page and Summary panel**
(`tests/e2e/test_profile_and_stats_pages.py`):

- **Full flow:** log in → Profile → change password → logged out → the old
  password fails → log in with the new one → Profile works again. The old token
  gets 401 from the API.
- **Profile:** shows the current details, updates username and email (the
  "Logged in as" bar follows), sends only the changed fields, a taken username
  or email shows the error.
- **Negative:** logged-out visitor, wrong current password (400, still logged
  in), every client-side check (short or invalid username, bad email, nothing
  changed, empty current password, weak or mismatched new password, same as
  the current one) with no request sent, password changed on another device,
  Log out.
- **Summary panel:** empty state (0 and "—"), existing calculations, values
  update after Add, Edit and Delete, other users' calculations are not counted,
  hidden when logged out.

**Playwright scenarios beyond the requirements**
(`tests/e2e/test_charts_and_security_pages.py`):

- **Charts:** empty charts, bars and tooltips for existing calculations, charts
  updating after Add and Delete, switching between 7, 30 and 90 days, days
  counted in the browser's time zone; negative: an unknown time zone falls
  back to UTC, a server error is shown, hidden when logged out.
- **Rate limiting:** the login page shows "Too many failed login attempts"
  after 5 wrong passwords (even the right one is then refused), other accounts
  are not affected, and the Profile page blocks after 5 wrong current passwords.
- **Content-Security-Policy:** every page works with no CSP errors, a script
  injected into the page is blocked, and the app can't be shown in a frame.

---

## CI/CD with GitHub Actions and Docker Hub

The workflow in `.github/workflows/ci-cd.yml` runs on every push and on pull
requests to `main`.

1. **Test job** (with a PostgreSQL 17 service):
   - installs the dependencies
   - runs the migrations and `alembic check` (the models must match the migrations)
   - runs the unit tests, then the integration tests with **at least 90 % coverage**
   - installs Chromium and runs the Playwright browser tests
   - uploads the test results and coverage report
2. **Image job** (only if the tests pass):
   - builds the Docker image
   - scans it with **Trivy** and fails if it finds CRITICAL or HIGH
     vulnerabilities that already have a fix available
   - on a push to `main`, pushes it to Docker Hub as
     [`av477/advanced-feature_final_project`](https://hub.docker.com/r/av477/advanced-feature_final_project)
     with the tags `latest` and the commit SHA

**Set up Docker Hub publishing once:**

1. On Docker Hub, go to **Account settings → Personal access tokens** and create
   a token with *Read & Write* access.
2. In the GitHub repository, go to **Settings → Secrets and variables → Actions**
   and add two repository secrets:
   - `DOCKERHUB_USERNAME`: your Docker Hub username
   - `DOCKERHUB_TOKEN`: the access token from step 1
3. Push to `main`. The image appears on Docker Hub after the workflow finishes.

**Run the published image from Docker Hub:**

Docker Hub repository:
**https://hub.docker.com/r/av477/advanced-feature_final_project**

The image needs a PostgreSQL database. The container runs the migrations
(`alembic upgrade head`) every time it starts.

```bash
docker pull av477/advanced-feature_final_project:latest

# A network so the app can reach the database by name
docker network create bread-net

docker run -d --name bread-db --network bread-net \
  -e POSTGRES_USER=appuser -e POSTGRES_PASSWORD=apppassword -e POSTGRES_DB=secure_users \
  postgres:17

docker run -d --name bread-api --network bread-net -p 8000:8000 \
  -e DATABASE_URL=postgresql+psycopg2://appuser:apppassword@bread-db:5432/secure_users \
  -e JWT_SECRET_KEY=change-me-to-a-long-random-value \
  av477/advanced-feature_final_project:latest
```

Then open http://localhost:8000. (If the app starts before the database is
ready, run `docker restart bread-api`.) To clean up:

```bash
docker rm -f bread-api bread-db && docker network rm bread-net
```

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `port is already allocated` when starting Docker | Use `DB_PORT` / `API_PORT` (see [Run the app with Docker](#run-the-app-with-docker-recommended)) or stop whatever uses the port |
| `failed to connect to the docker API` | Start Docker Desktop and wait until it says it's running |
| The app exits with a database error | Make sure PostgreSQL is running and `DATABASE_URL` is correct; with Docker, check `docker compose logs db` |
| My calculations says "You need to be logged in" | Log in again; tokens expire after 30 minutes by default |
| Browser tests fail with "Executable doesn't exist" | Run `playwright install chromium` |
| `alembic check` fails in CI | A model changed without a migration: create one with `alembic revision --autogenerate -m "..."` |
| Login or sign-up answers 429 "Too many ..." | The rate limit is working: wait for the time in the message, or restart the app to clear the counters (they are kept in memory) |
| A page you added does nothing in the browser | The CSP blocks scripts without the nonce: write `<script nonce="{{ request.state.csp_nonce }}">` and don't use `onclick=""` or `style=""` |
