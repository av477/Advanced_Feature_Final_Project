# Reflection: Final Project, Advanced Feature

My final project extends my Assignment 14 calculator: a FastAPI app with JWT
login, BREAD operations on saved calculations, a browser front end, three
levels of tests, and a CI/CD pipeline that publishes a Docker image.

## What I built

- **Power and Modulus.** Calculations use single-table inheritance, so each
  new type was one subclass and one enum value; the factory and BREAD routes
  needed no changes. Migration `0002` widened the CHECK constraints. The edge
  cases were real decisions: `0 ^ -1` and `(-8) ^ 0.5` are rejected (Python's
  `**` would return a complex number), and Modulus keeps Python's sign rule
  (`-7 mod 3 = 2`), documented and tested.
- **Profile and password change.** Users can change their username, email and
  password (the current password is required). Because JWTs are stateless, I
  added a `token_version` column (migration `0003`): a password change bumps
  it, and every older token is rejected with a clear 401.
- **Report/History.** A Summary panel shows totals, counts per operation,
  averages and the last calculation, computed by one `GROUP BY` query. Sums
  use `NUMERIC` so huge values can't overflow.
- **Beyond the requirements.** SVG charts of activity per operation and per
  day (in the user's own time zone, with no chart library); rate limiting of
  failed logins, password changes and sign-ups (429); and strict security
  headers, including a Content-Security-Policy with per-request nonces that a
  Playwright test proves blocks an injected script.

## Key lessons

- **Authorization is not authentication.** The routes existed, but anyone
  could read or edit anyone's data. Every route now takes the owner from the
  token, and other users' records return 404, not 403, so nothing leaks.
- **Validate in layers.** The page gives fast feedback, Pydantic gives clear
  API errors, the models enforce the math, and the database constraints make
  invalid data impossible.
- **Reliable tests need care.** I wait for specific responses instead of
  sleeping, prove client-side checks by asserting no request was sent, and
  give every test its own user. A test that passed by luck (identical
  `now()` timestamps in one transaction) taught me to run new tests repeatedly.
- **A good design makes new features small**, and existing tests must be
  revisited: old tests used "Power" as an *invalid* type.

## Deployment

Docker Compose starts the database, runs `alembic upgrade head`, then the API,
using health checks rather than sleeps. CI runs all three test suites (90 %
coverage minimum) and `alembic check`, scans the image with Trivy, and pushes
to Docker Hub from `main`. One Trivy failure on a fixed glibc CVE taught me
that a cached `apt-get upgrade` layer can silently keep old packages; a daily
cache-bust argument fixed it. The container runs as a non-root user and
secrets live in GitHub Actions secrets.

## Results and next steps

**597 unit and integration tests** and **140 Playwright tests** pass with
99 % coverage (up from 348 and 69 in Assignment 14). Next I would add a
"forgot password" flow, custom chart date ranges, Redis-backed rate limits,
paging for Browse, and an HttpOnly cookie instead of `localStorage` for the
token.
