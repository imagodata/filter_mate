"""
What stands between a request and the routes, besides the API key (``auth.py``): pure ASGI middlewares.

``create_app`` (``factory.py``) says in which order they run.
"""

import re
from typing import Iterable

from fastapi import status
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Receive, Scope, Send

from ..config import _LOOPBACK_HOSTS

# P1-API-HARDEN (audit 2026-04-29): cap request body at 1 MiB so a
# malicious caller can't DoS the QGIS process by streaming gigabytes
# into ``POST /filters/apply`` (which accepts arbitrary expression
# strings). 1 MiB is two orders of magnitude above any legitimate
# filter expression — operators can override per-deployment via the
# ``FILTERMATE_API_MAX_BODY_BYTES`` env var.
_DEFAULT_MAX_BODY_BYTES = 1 * 1024 * 1024


class BodySizeLimitMiddleware:
    """Reject request bodies over the configured cap with HTTP 413.

    Pure ASGI: the declared ``Content-Length`` is checked first (cheap
    wall for well-behaved clients), then the body is read here while the
    bytes actually received are counted, so a chunked upload without
    ``Content-Length`` hits the same ceiling. The body read (at most the
    cap) is then replayed to the application.
    """

    # Newer Starlette renamed this constant to ``HTTP_413_CONTENT_TOO_LARGE``;
    # fall back to the legacy spelling so the middleware works against
    # both versions without emitting a DeprecationWarning.
    _STATUS_413 = getattr(
        status, "HTTP_413_CONTENT_TOO_LARGE", 413
    )

    def __init__(self, app: ASGIApp, max_body_bytes: int = _DEFAULT_MAX_BODY_BYTES) -> None:
        self.app = app
        self._max_body_bytes = max_body_bytes

    async def _reject(self, scope: Scope, receive: Receive, send: Send) -> None:
        response = JSONResponse(
            status_code=self._STATUS_413,
            content={
                "detail": "Request body too large",
                "max_bytes": self._max_body_bytes,
            },
        )
        await response(scope, receive, send)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        try:
            declared = int(Headers(scope=scope).get("content-length") or 0)
        except ValueError:
            declared = 0  # not trusted: the bytes received are counted below
        if declared > self._max_body_bytes:
            await self._reject(scope, receive, send)
            return

        chunks = []
        size = 0
        while True:
            message = await receive()
            if message["type"] != "http.request":
                # Client gone before the end of the body: answer anyway, an
                # outer BaseHTTPMiddleware fails (500) when no response comes.
                response = JSONResponse(status_code=400, content={"detail": "Request body incomplete"})
                await response(scope, receive, send)
                return
            body = message.get("body", b"")
            size += len(body)
            if size > self._max_body_bytes:
                await self._reject(scope, receive, send)
                return
            chunks.append(body)
            if not message.get("more_body", False):
                break

        replayed = False

        async def replay() -> dict:
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": b"".join(chunks), "more_body": False}
            return await receive()  # later calls wait for the disconnect, as usual

        await self.app(scope, replay, send)


_PORT = re.compile(r"[0-9]{1,5}")


def _host_name(value: str) -> str:
    """Host of a ``Host`` header without its port (``[::1]:8000`` -> ``::1``), "" when malformed.

    Only a numeric ``:port`` may follow the host: ``[::1]evil`` or
    ``127.0.0.1:abc`` name no loopback host.
    """
    value = (value or "").strip().lower()
    if value.startswith("["):
        end = value.find("]")
        if end <= 0:
            return ""
        host, rest = value[1:end], value[end + 1:]
    elif value.count(":") == 1:
        host, port = value.split(":", 1)
        rest = ":" + port
    else:
        return value  # no port, or a bare IPv6 address
    if rest and not (rest.startswith(":") and _PORT.fullmatch(rest[1:])):
        return ""
    return host


class LoopbackHostMiddleware:
    """Refuse requests whose ``Host`` header is not a loopback name.

    A loopback bind keeps other machines out, not web pages: through DNS
    rebinding a hostile page gets its own host name resolved to 127.0.0.1
    and talks to the API as a same-origin page, past CORS. Its requests
    still carry that host name, so only ``127.0.0.1``, ``localhost`` and
    ``::1`` (any port) are served. A request without ``Host`` (HTTP/1.0) is
    served: a browser always sends one.
    """

    def __init__(self, app: ASGIApp, allowed_hosts: Iterable[str] = _LOOPBACK_HOSTS) -> None:
        self.app = app
        self._allowed_hosts = frozenset(allowed_hosts)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        host = Headers(scope=scope).get("host") if scope["type"] == "http" else None
        if host is not None and _host_name(host) not in self._allowed_hosts:
            response = JSONResponse(status_code=400, content={"detail": "Invalid host header"})
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)


_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def _is_json(content_type: str) -> bool:
    media = content_type.split(";", 1)[0].strip().lower()
    return media == "application/json" or (media.startswith("application/") and media.endswith("+json"))


class CrossSiteWriteGuard:
    """Refuse changes asked by another web site (CSRF), and bodies that are not JSON.

    A browser sends a cross-site "simple" request — a form post, a no-cors
    fetch — with no pre-flight, so CORS never gets a say: on a loopback API
    without a key, any page the user visits could undo a filter or apply a
    favorite. Such a request carries the page's ``Origin`` (or at least
    ``Sec-Fetch-Site: cross-site``): a request that is not a read is refused
    (403) unless that origin is the API's own (its ``/docs`` page) or listed
    in ``cors_origins``. Non-browser clients send neither header. A body must
    be JSON (415): a form can only post urlencoded, multipart or plain text.
    """

    def __init__(self, app: ASGIApp, allowed_origins: Iterable[str] = ()) -> None:
        self.app = app
        self._allowed_origins = frozenset(allowed_origins)

    def _origin_allowed(self, origin: str, scope: Scope, headers: Headers) -> bool:
        if "*" in self._allowed_origins or origin in self._allowed_origins:
            return True
        own = f"{scope.get('scheme', 'http')}://{headers.get('host', '')}"
        return origin.lower() == own.lower()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] in _SAFE_METHODS:
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        origin = headers.get("origin")
        if origin is not None:
            refused = not self._origin_allowed(origin, scope, headers)
        else:
            refused = headers.get("sec-fetch-site", "").lower() == "cross-site"
        if refused:
            response = JSONResponse(status_code=status.HTTP_403_FORBIDDEN,
                                    content={"detail": "Cross-site request refused (origin not in cors_origins)"})
            await response(scope, receive, send)
            return
        content_type = headers.get("content-type")
        try:
            has_body = int(headers.get("content-length") or 0) > 0
        except ValueError:
            has_body = True
        has_body = has_body or "chunked" in headers.get("transfer-encoding", "").lower()
        if (content_type is not None or has_body) and not _is_json(content_type or ""):
            response = JSONResponse(status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                                    content={"detail": "Content-Type must be application/json"})
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)
