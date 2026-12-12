# Reflection: Final Project, Advanced Feature

## Overview

My final project builds on the calculator application I developed through the
course. Its starting point is my Assignment 14 project: a FastAPI app with JWT
registration and login, complete BREAD operations for saved calculations, a
browser front end, three levels of automated tests, and a CI/CD pipeline that
publishes a Docker image. For the final project I added three advanced
features on top of this foundation:

1. two new calculation types, **Power** and **Modulus**;
2. a **user profile and password change** page;
3. a **Report/History** summary of each user's calculations.

## Feature 1: Power and Modulus

### What I built and why

From the suggested options I chose **Additional Calculation Type** and added
two operations:

- **Power** (`a ^ b`), e.g. `2 ^ 10 = 1024`, `9 ^ 0.5 = 3`, `2 ^ -2 = 0.25`.
- **Modulus** (`a mod b`), the remainder of a division, e.g. `17 mod 5 = 2`.

I chose this feature because it touches every layer of the application
(enum, ORM models, database constraints and migration, Pydantic schemas,
routes, two web pages and three test suites) while building directly on the
design I had already created. It was a good test of whether that design was
really extensible.

### How it works

- **Models.** Calculations use single-table inheritance: each type is a
  SQLAlchemy subclass with its own `_apply` method, and the `type` column picks
  the subclass when a row is loaded. Adding a type meant adding one subclass
  (`Power`, `Modulus`) and one enum value. The factory, the BREAD routes and
  the "result too large" check all worked with the new types **without any
  changes**. This was the moment the earlier design paid off.
- **Database migration.** The table has CHECK constraints that only allowed
  the original four types and refused `b = 0` for Divide. I wrote migration
  `0002` to widen both: allow `Power` and `Modulus`, and refuse `b = 0` for
  Modulus too. PostgreSQL can't edit a CHECK constraint, so the migration drops
  and recreates each one inside the migration's transaction. The downgrade
  restores the old constraints; because the old schema can't hold the new
  types, it deletes those rows first, and I documented that.
- **Validation at three levels.** Pydantic rejects `b = 0` for Modulus with a
  clear message. The models enforce Power's rules, which depend on both
  numbers. The page checks the same rules before sending anything, and the
  database constraint is the last guard.
- **Front end.** Both pages list *Power (a ^ b)* and *Modulus (a mod b)*.
  My calculations shows them as `2 ^ 10` and `17 mod 5` and checks the new
  rules on Add and on Edit.

### Edge cases I had to decide

Power and Modulus have more edge cases than the original four operations, and
deciding them was the most interesting part of the feature:

- **0 to a negative power** (`0 ^ -1`) would mean `1 / 0`, so it is rejected
  with "Cannot raise 0 to a negative power".
- **A negative number to a fractional power** (`(-8) ^ 0.5`) has no real
  answer. Python's `**` operator silently returns a *complex number* here,
  which the API couldn't store or return as JSON. So I used `math.pow`
  instead and check this case first, giving the clear message "A negative number can
  only be raised to a whole-number power". Whole-number powers of negative
  numbers (`(-2) ^ 3 = -8`) still work.
- **Huge results** (`10 ^ 400`) make `math.pow` raise `OverflowError`, which
  the existing base-class logic already turns into "Result is too large to
  store".
- **Modulus with negative numbers.** Languages disagree: Python's `%` gives
  `-7 % 3 = 2` (sign of b), while `math.fmod` and JavaScript give `-1` (sign of
  a). I kept Python's `%`, documented it in the README, and tested it so the
  behaviour can't change by accident.

### How I tested it

- **Unit** (`tests/unit/test_power_modulus.py`): correct results, including
  fractional and negative exponents and negative modulus; every error rule;
  the factory returning the new subclasses; the text expression; and the
  Pydantic schema accepting the new types in any letter case.
- **Integration** (`tests/integration/test_power_modulus.py`): creating,
  reading, browsing and editing the new types through the API against real
  PostgreSQL; checking the stored rows; error responses that leave the table
  unchanged; the database refusing a Modulus by zero inserted with raw SQL;
  and the migration itself, including downgrading to `0001` and upgrading
  again.
- **End-to-end** (`tests/e2e/test_power_modulus_pages.py`): Playwright uses
  both pages to calculate, add, view, edit and delete Power and Modulus
  calculations; checks that the client-side rules stop the request (no `POST`
  or `PATCH` is sent); and checks that a server error ("Result is too large to
  store") is shown.

### Challenges

- **Old tests used "Power" as the example of an invalid type.** Several
  existing tests checked that an unknown type such as "Power" is rejected.
  Once Power became valid, those tests would have failed or, worse, tested
  nothing. I changed them to use "Root", which is still not a supported type.
- **A test expectation that didn't match the math library.** My first unit test
  expected `2 ^ 3` to print as `8`, but `math.pow` always returns a float, so it
  printed `8.0`. The code was right and the test was wrong, which reminded me to
  check *why* a test fails before changing code.
- **Keeping the database and the models in step.** Changing a CHECK constraint
  in the model does nothing to an existing database. CI's `alembic check`
  doesn't compare CHECK constraints, so I added an integration test that reads
  the constraints from PostgreSQL and confirms the migration widened them.

### What I learned

- A good design makes new features small: the new types needed one subclass
  each, and none of the five BREAD routes changed.
- Every validation rule belongs in more than one place (page, schema, model,
  database), each with a different job: fast feedback for the user, clear API
  errors, correct math, and data that can never be invalid.
- "Edge cases" are product decisions. The modulus sign rule is not a bug in
  either language; it's a choice I had to make, document and test.

## Feature 2: User profile and password change

### What I built

A **Profile** page where a logged-in user can change their username and/or
email, and change their password. Behind it are two new routes:
`PATCH /users/me` and `POST /users/me/password`. The new password is checked
with the same strength rules as registration, must differ from the current one,
and is stored only as a bcrypt hash. The user must type their **current**
password, so someone who has only stolen a token can't take over the account.

### The interesting part: logging out old tokens

My JWTs are stateless: the server doesn't keep a list of them, so a token stays
valid until it expires. That means after a password change, an old token (for
example on a stolen laptop) would still work for up to 30 minutes, which defeats
much of the point of changing the password.

I solved it with a **token version**. Each user has a `token_version` column
(migration `0003`), and every token carries the version it was issued with in a
`ver` claim. A password change adds 1 to the version, and `get_current_user`
rejects any token whose `ver` doesn't match with a clear 401: "Your password
was changed. Please log in again." This needs no block list and only one
integer per user. Tokens issued before the feature existed have no `ver`, so I
treat a missing claim as version 0; they keep working until the first password
change. The front end matches this: after a successful change the Profile page
forgets its own token and asks the user to log in again.

### Edge cases

- **A taken username or email** gives 409. Instead of checking first and then
  saving (two users could race between those steps), I let the database's
  unique constraint decide and turn the `IntegrityError` into a 409.
- **Lowercase.** Usernames and emails are saved in lowercase, as at
  registration, so `Alice` and `alice` can't both exist.
- **Only changed fields are sent** by the page, and the schema forbids any
  other field, so the request can't sneak in something like `password_hash`.
- **Wrong current password** is a 400 (the request is understood but can't be
  carried out), not a 401, because the token itself is fine; a 401 would make
  the page log the user out by mistake.

### How I tested it

- **Unit:** the `ProfileUpdate` and `PasswordChange` schemas (lowercasing,
  every rule and its message) and the token version (round trip, missing
  `ver` = 0, invalid `ver` such as `"1"` or `true` is rejected).
- **Integration:** the change is saved in PostgreSQL; the stored hash is new
  and matches only the new password; `token_version` goes up; the old token
  gets 401 on every protected route; logging in works only with the new
  password; a wrong current password changes nothing.
- **End-to-end:** the full flow (log in → Profile → change password → log in
  again with the new password, while the old one fails), the profile update,
  duplicate errors, and every client-side check with no request sent.

## Feature 3: Report/History (usage statistics)

### What I built

A **Summary** panel on My calculations shows the total number of
calculations, the count for every operation, the most used operation, the
averages of `a`, `b` and the result, and the time of the last calculation. It
is filled from a new route, `GET /calculations/stats`, and refreshed after
every Add, Edit and Delete.

### Design decisions

- **One query, done by the database.** Instead of loading every calculation
  into Python, the route runs one `GROUP BY type` query that returns the count,
  sums and first/last time for each operation. The work stays in PostgreSQL
  and the cost doesn't grow with the size of the rows sent to Python.
- **A pure function for the logic.** `summarize()` takes those per-type rows
  and builds the report. Because it doesn't touch the database, the unit tests
  can check empty data, ties and averages directly.
- **No overflow.** Each value can be close to the float limit (~1e308), so
  adding two of them would overflow. The sums are taken as `NUMERIC` (exact
  decimals) and divided before converting back to float.
- **Route order.** `/calculations/stats` must be declared before
  `/calculations/{calculation_id}`, otherwise FastAPI would try to read "stats"
  as an id and answer 422. A test checks this.
- **Every operation is listed**, even with a count of 0, so the page doesn't
  have to know which types exist.

### How I tested it

- **Unit:** `summarize()` with no data, one type, several types, a tie,
  negative numbers and huge sums.
- **Integration:** the route with real data, after edits and deletes, with two
  users (each sees only their own numbers), with huge values, and without a
  token.
- **End-to-end:** the empty state, existing data, the tiles changing after
  Add, Edit and Delete in the browser, and another user's calculations not
  being counted.

### Challenges for features 2 and 3

- **A new request broke an old test.** One existing browser test recorded every
  request after the page loaded and expected none. The Summary panel now loads
  a moment after the table, so its `GET /calculations/stats` sometimes landed
  in that list. I made the panel mark itself as loaded (`data-loaded`) and the
  test wait for that, which removed the timing problem instead of hiding it.
- **Stateless tokens can't be "revoked".** Logging out old tokens after a
  password change needed a design change (the token version), not just a new
  route.
- **Choosing status codes.** Deciding between 400 and 401 for a wrong current
  password mattered for the front end, because the page treats every 401 as
  "your login is gone".

## Beyond the requirements: charts and security

After the three required features worked, I added two improvements that
each extend something already there.

### Charts on the Summary panel

The Summary panel now has two charts: calculations per operation, and
calculations per day for the last 7, 30 or 90 days. The per-day data comes
from a new route, `GET /calculations/stats/daily`.

- **Time zones turned out to be the real problem.** "Calculations per day"
  sounds simple, but a day starts at a different moment in New York than on
  the UTC clock of the database. A calculation made at 10 pm in New York is
  already the next day in UTC. The page now sends the browser's time zone, and
  PostgreSQL works out "today" and each day's boundaries in that zone. Because
  the zone name ends up in SQL, the schema only accepts names from the
  official IANA list; `ZoneInfo()` alone would also have accepted "localtime",
  which is just a file on some machines. To test the time zones I used
  `UTC-12` and `UTC+14`: they are 26 hours apart, so the same moment is
  *always* on two different dates, and the test can't pass by luck.
- **No chart library.** I drew the bars as SVG with about 100 lines of
  JavaScript instead of loading Chart.js from a CDN. A CDN script would have
  forced me to weaken the Content-Security-Policy described below, and the
  charts only need bars, labels and tooltips.
- **Keeping the query fast.** The date filter compares `created_at` directly
  with a timestamp (midnight in the user's zone), instead of converting every
  row's `created_at` to a date first. That way PostgreSQL can use the
  `(user_id, created_at)` index to find just that range.

### Rate limiting and security headers

- **Rate limiting.** Without a limit, anyone could try thousands of passwords
  against one account. Now 5 failed logins for an account (or 20 from one
  address across all accounts) within 5 minutes give **429 Too Many
  Requests** until the window has passed, even for the right password. The
  same applies to wrong current passwords on the password form, and sign-ups
  are limited to 10 per address per hour. Only *failures* count, so normal
  users never notice it. I wrote a small sliding-window limiter instead of
  adding a library, which let me unit test it with a fake clock ("wait five
  minutes" takes no time at all).
- **A lesson from the tests.** The first full test run after adding the limits
  failed with hundreds of 429 errors: every test request comes from the same
  test client "address", so the earlier tests used up the sign-up limit for
  the later ones. The limiter was working. The fix was a fixture that resets
  the counters before each test, plus higher per-address limits for the
  browser-test server (all its requests come from `127.0.0.1`).
- **Content-Security-Policy with nonces.** The CSP tells the browser to run
  only scripts that carry a random *nonce*, a new value for every response.
  The pages' own `<script>` tags carry it; a script injected through an XSS bug
  can't, so the browser blocks it. A Playwright test proves this by injecting
  a script and checking that it never ran. This only worked because the pages
  had no inline `onclick=""` handlers or `style=""` attributes; a unit test now
  checks every page for them, so a future change can't silently break a page.
  The other headers forbid framing (clickjacking), MIME sniffing and caching
  of login answers.

## The foundation: complete BREAD functionality (Assignment 14)

In Assignment 14 I extended my Assignment 13 project (JWT registration and
login) into a full BREAD application for calculations:

- **Back end:** five FastAPI routes under `/calculations` (Browse, Read, Edit,
  Add, Delete), all protected by the JWT login token and limited to the
  logged-in user's own data.
- **Front end:** a new **My calculations** page with forms and controls for
  every operation, plus client-side validation.
- **Tests:** updated integration tests for the secured API and a new
  Playwright suite covering positive and negative scenarios in a real browser.

## Key experiences and what I learned

### 1. "The routes exist" is not the same as "the feature is done"

When I started, my project already had `GET`, `POST`, `PATCH` and `DELETE`
routes for `/calculations` from earlier modules. At first glance BREAD looked
finished. Looking closer, none of the routes checked who was calling: anyone
could list every user's calculations, edit or delete them, and `POST` trusted a
`user_id` sent in the request body. The assignment asked for calculations
"belonging to the logged-in user", so the real work was **authorization**, not
new routes.

I fixed this by adding the `get_current_user` dependency to every route and
taking the owner from the token instead of the request body. This taught me
the difference between *authentication* (who are you?) and *authorization*
(are you allowed to touch this record?). The login from Assignment 13 only
solved the first one.

### 2. Returning 404 instead of 403 for other users' data

When user B asks for user A's calculation, I return **404 Not Found**, the same
answer as for an id that doesn't exist. A 403 would confirm that the id is real
and belongs to someone else. Using one answer for both cases leaks nothing. I
applied the same rule to `GET /users/{id}/calculations`, which also turned out
to be readable by anyone.

### 3. Client-side validation is for the user, server-side validation is for security

On the front end I check that both numbers are filled in, that they really are
numbers, that division by zero is not attempted, and that the operation is one
of the four allowed. I used text inputs with a number pattern instead of
`<input type="number">`, because the browser silently turns invalid text into an
empty value, which makes the check harder to explain to the user and harder to
test. The server still validates everything with Pydantic, so someone who
edits the page or calls the API directly can't store bad data. One Playwright
test proves this by injecting a fake "Power" operation into the page.

### 4. Handling an expired login gracefully

JWTs expire (30 minutes here). I made every API call on the page go through one
helper: if any response is **401**, the page clears the stored token, hides the
user's data, and shows "Your session has expired. Please log in again." Putting
this in one place meant I didn't have to repeat the logic for each of the five
operations.

### 5. Writing reliable Playwright tests

- **Waiting for the right thing.** Instead of sleeping, I used
  `page.expect_response(...)` to wait for a specific API call and then checked
  its status code, and Playwright's `expect(...)` assertions, which retry until
  the page updates.
- **Proving nothing was sent.** For the validation tests I recorded every
  request the page made to `/calculations` and asserted that no `POST` or
  `PATCH` went out. This shows the client-side check really stopped the
  request, not just that an error message appeared.
- **Dialogs.** Delete uses `confirm()`. Playwright dismisses dialogs by
  default, so I had to accept them explicitly with `page.once("dialog", ...)`,
  and I added a test for the cancel path too.
- **Independent tests.** The browser tests share one database, so every test
  registers its own user with a random email. This keeps the tests from
  affecting each other.

## Deployment: Docker, CI/CD and Docker Hub

### Running the app in containers

The app runs with `docker compose` as three services: PostgreSQL (`db`), a
one-off `migrate` service that runs `alembic upgrade head`, and the `api`.
Two details mattered:

- **Start order.** The API must not start before the database accepts
  connections and the tables exist. `depends_on` with
  `condition: service_healthy` (database health check with `pg_isready`) and
  `condition: service_completed_successfully` (migrations finished) solves this
  without any "sleep and hope" scripts.
- **Migrations instead of `create_all()`.** The schema is created and changed
  only by Alembic, both locally and in CI. CI also runs `alembic check`, which
  fails if a model was changed without a matching migration. This catches a
  mistake that would otherwise only show up after deployment. The final project
  needed two new migrations (`0002` for Power and Modulus, `0003` for
  `users.token_version`). I documented how to apply, inspect, undo and create
  migrations in a "Database migrations (Alembic)" section of the README, so
  anyone with an older copy of the database knows to run `alembic upgrade head`.

### The CI/CD pipeline

Every push runs the GitHub Actions workflow:

1. **Test job:** a PostgreSQL 17 service container, migrations, unit tests,
   integration tests with a **90 % coverage minimum**, then Chromium and the
   Playwright tests. Running the browser tests in CI was the biggest change from
   earlier assignments: a broken page now blocks the deployment, not just a
   broken API.
2. **Image job:** runs only if all tests pass. It builds the Docker image,
   scans it with **Trivy**, and on `main` pushes it to Docker Hub
   (`av477/advanced-feature_final_project`) tagged both `latest`
   and with the commit SHA. The SHA tag means any deployed version can be
   traced back to its exact commit.

### What I learned from deployment

- **Security scanning can fail a build that has nothing to do with my code.**
  Trivy reports vulnerabilities in the operating-system packages of the base
  image. The Dockerfile runs `apt-get upgrade` so the image includes the latest
  Debian security fixes, and the scan only fails on problems that already have
  a fix available.
- **The build cache can hide security fixes.** Later, Trivy failed on two HIGH
  findings in `libc6` and `libc-bin` (CVE-2026-136270): the image had glibc
  `2.41-12+deb13u5`, but Debian had already released the fix in `deb13u6`.
  The Dockerfile already ran `apt-get upgrade`, so at first this made no sense.
  The cause was CI's Docker layer cache (`cache-from: type=gha`): the
  `apt-get upgrade` layer was reused from an older build, so the upgrade never
  actually ran again. I fixed it by passing the current date as a build
  argument (`APT_CACHE_BUST`) that the upgrade step uses, so that layer is
  rebuilt once a day, and by setting `pull: true` so CI always starts from the
  newest `python:3.12-slim` base image. Lesson: a cached layer is a snapshot of
  the past, and for security updates "cached" can mean "out of date".
- **Least privilege in the container.** The app runs as an unprivileged `app`
  user, not root, and has a `HEALTHCHECK` that calls `/health`, so Docker can
  tell when the app is actually ready.
- **Secrets stay out of the repository.** The Docker Hub token is stored as a
  GitHub Actions secret (`DOCKERHUB_TOKEN`), and the workflow stops with a
  clear error message if the secrets are missing instead of failing in an
  unclear way. The JWT signing key comes from an environment variable;
  the value in `docker-compose.yml` is only a local development default.
- **Image naming.** Because I started the final project from a copy of
  Assignment 14, the workflow was still set to push to the Assignment 14 image
  name. Renaming it to `advanced-feature_final_project` (Docker image names
  must be lowercase) made sure the final project gets its own Docker Hub
  repository instead of overwriting the old one.

## Challenges

- **A test that passed by luck.** I wrote an integration test that checked
  Browse returns calculations oldest first. It passed the first time and failed
  later. The cause: the integration tests run inside one database transaction,
  and PostgreSQL's `now()` returns the *same* time for the whole transaction,
  so all rows had identical `created_at` values and the order fell back to the
  random UUID. I changed the test to check the actual ordering rule
  (`created_at`, then `id`) instead of assuming insert order. Lesson: run new
  tests several times before trusting them.
- **Updating existing tests.** Securing the routes broke many older tests that
  called the API without a token. I added a shared `make_user` fixture that
  registers a user, logs in and returns the `Authorization` header, which made
  the updates short and consistent.
- **Keeping the test database separate.** The test setup drops and recreates
  all tables. I ran the tests against a throwaway PostgreSQL container on a
  different port so they could never wipe the data of the app running in
  `docker compose`.
- **Project setup.** Each step started from a copy of the previous one
  (Assignment 13 → Assignment 14 → final project), so each time I had to rename
  the leftover project and Docker image names.

## Results

- **597 unit and integration tests** and **140 Playwright browser tests** pass
  (up from 348 and 69 in Assignment 14), with 99 % code coverage. Of these,
  101 unit and integration tests and 20 browser tests cover the charts, rate
  limiting and security headers.
- `alembic check` confirms the models and migrations match.
- CI runs all three test suites, requires at least 90 % coverage, scans the
  Docker image with Trivy, and pushes it to Docker Hub from `main`.

## What I would improve next

- Add more operation types the same way, such as square root or logarithm.
- Add a "forgot password" flow by email, and let users delete their account.
- Let the user pick any date range for the charts (for example "last month"),
  not only the last 7, 30 or 90 days.
- Keep the rate-limit counters in Redis, so they survive a restart and work
  with several app processes.
- Allow changing the operation type when editing (this needs care because each
  type is a different SQLAlchemy subclass in single-table inheritance).
- Add a `PUT` route for full replacement alongside `PATCH`.
- Add paging and sorting to Browse for users with many calculations.
- Require a login for `GET /users/{id}` as well, which still shows any user's
  username and email.
- Store the token in an HttpOnly cookie instead of `localStorage`, so scripts
  on the page can't read it.
