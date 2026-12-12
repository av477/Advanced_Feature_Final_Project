FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Run as an unprivileged user instead of root.
RUN groupadd --system app && useradd --system --gid app --home /app app

# Install every Debian security fix released since the base image was built
# (e.g. zlib1g, libzstd1), so the Trivy scan in CI doesn't fail on OS packages
# that already have a fixed version.
# CI passes today's date as APT_CACHE_BUST: without it the build cache would
# keep reusing an old copy of this layer and never pick up newer fixes
# (e.g. libc6 / libc-bin for CVE-2026-136270, fixed in 2.41-12+deb13u6).
ARG APT_CACHE_BUST=""
RUN echo "apt cache bust: ${APT_CACHE_BUST}" \
    && apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app ./app
COPY alembic ./alembic
COPY alembic.ini .

USER app
EXPOSE 8000

# The slim image has no curl, so the health check uses Python itself.
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health', timeout=3)"

# Bring the database schema up to date, then start the API.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 8000"]
