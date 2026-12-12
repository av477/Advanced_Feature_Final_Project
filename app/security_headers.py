"""Security headers added to every response.

The most important one is the Content-Security-Policy (CSP). It tells the
browser to run only scripts and styles that this server marked with a
one-time random *nonce*. The pages' own ``<script nonce="...">`` blocks carry
it, but a script injected into the page (cross-site scripting, XSS) can't
know it, so the browser refuses to run it. Scripts from other sites, inline
``onclick=""`` handlers and ``javascript:`` links are blocked too.

The interactive API docs (/docs, /redoc) load their code from a CDN and use
inline scripts, so they get the other headers but no CSP.
"""

import secrets

from fastapi import Request

from app.config import get_settings

# Pages that must work without the CSP (FastAPI's Swagger UI and ReDoc).
CSP_EXEMPT_PATHS = {"/docs", "/docs/oauth2-redirect", "/redoc"}


def content_security_policy(nonce: str) -> str:
    return "; ".join(
        [
            "default-src 'self'",
            f"script-src 'self' 'nonce-{nonce}'",
            f"style-src 'self' 'nonce-{nonce}'",
            "img-src 'self' data:",
            "connect-src 'self'",
            "font-src 'self'",
            "object-src 'none'",
            "base-uri 'none'",
            "form-action 'self'",
            "frame-ancestors 'none'",
        ]
    )


# Headers that don't depend on the request.
STATIC_HEADERS = {
    # Don't guess a file's type from its content (e.g. treat text as script).
    "X-Content-Type-Options": "nosniff",
    # Never show the app inside another site's frame (clickjacking).
    "X-Frame-Options": "DENY",
    # Don't send our URLs to other sites in the Referer header.
    "Referrer-Policy": "no-referrer",
    # The app needs none of these browser features.
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
    # Keep other sites' windows from getting a handle on ours.
    "Cross-Origin-Opener-Policy": "same-origin",
}


async def add_security_headers(request: Request, call_next):
    """HTTP middleware: make a nonce for the templates, then set the headers."""
    nonce = secrets.token_urlsafe(16)
    # Templates read it as {{ request.state.csp_nonce }}.
    request.state.csp_nonce = nonce
    response = await call_next(request)

    for name, value in STATIC_HEADERS.items():
        response.headers.setdefault(name, value)
    if request.url.path not in CSP_EXEMPT_PATHS:
        response.headers["Content-Security-Policy"] = content_security_policy(nonce)
    if get_settings().hsts:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    # Login and account answers carry tokens or personal data: never cache them.
    if request.url.path.startswith(("/login", "/register", "/users")):
        response.headers["Cache-Control"] = "no-store"
    return response
