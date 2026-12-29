"""Browser sessions and protection against requests from other sites."""
import secrets
from urllib.parse import urlsplit

from fastapi import Request, Response

from app.services.errors import ApiError
from app.services.runs import RETENTION

COOKIE = "dp_session"


def current(request: Request):
    """The session of this browser, or None."""
    return request.app.state.runs.session(request.cookies.get(COOKIE))


def begin(request: Request, response: Response):
    found = current(request)
    if found:
        return found
    value = secrets.token_urlsafe(32)
    session_id = request.app.state.runs.new_session(value)
    response.set_cookie(COOKIE, value, max_age=int(RETENTION.total_seconds()), httponly=True, secure=True, samesite="strict", path="/")
    return session_id


def same_origin(request: Request):
    """Browsers always send Origin with a write. A missing header is refused as well."""
    origin = request.headers.get("origin", "")
    parts = urlsplit(origin)
    own = parts.scheme in ("http", "https") and parts.netloc == request.headers.get("host")
    if not own and origin not in request.app.state.settings.allowed_origins:
        raise ApiError(403, "origin_denied", "This request came from another site.")
