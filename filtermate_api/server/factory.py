"""
FilterMate API — FastAPI application.

``create_app`` builds the FastAPI app instance with:
- Lifespan management (startup / shutdown hooks)
- Health-check endpoint (GET /)
- The middlewares (``middleware.py``, ``auth.py``) and CORS
- The answers to the errors of the accessor
- The routes (``routers/``)
- Logging configuration
"""

import logging
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncGenerator, Optional

from fastapi import FastAPI, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .. import __version__
from ..accessors import PROTECTED_HEADER, FilterMateAccessor, FilterRejected, InMemoryAccessor, LayerProtected
from ..accessors.main_thread import QGISBusy
from ..config import APIConfig
from .auth import APIKeyMiddleware
from .middleware import _DEFAULT_MAX_BODY_BYTES, BodySizeLimitMiddleware, CrossSiteWriteGuard, LoopbackHostMiddleware
from .routers import export as export_router
from .routers import favorites as favorites_router
from .routers import filters as filters_router
from .routers import layers as layers_router
from .routers import map_context as map_context_router
from .routers import processing as processing_router
from .routers import layouts as layouts_router
from .routers import project as project_router

logger = logging.getLogger("filtermate_api")

# QGIS busy (main thread on a long task, FilterMate operation or filter task
# running): nothing was changed, the client retries after this many seconds.
_BUSY_RETRY_AFTER_SECONDS = 5


def _configure_logging(level: str) -> None:
    """Set up basic logging for the API process."""
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        stream=sys.stdout,
    )


def _ensure_core_importable(project_root: Path) -> None:
    """Make sure ``core`` package is importable by adding the project root to sys.path."""
    root_str = str(project_root)
    if root_str not in sys.path:
        sys.path.insert(0, root_str)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Application lifespan: runs on startup and shutdown."""
    config: APIConfig = app.state.config

    _configure_logging(config.log_level)
    _ensure_core_importable(config.project_root)

    logger.info(
        "FilterMate API v%s starting on %s:%s (debug=%s)",
        __version__,
        config.host,
        config.port,
        config.debug,
    )

    # --- Startup complete ---
    yield

    # --- Shutdown ---
    logger.info("FilterMate API shutting down.")


def create_app(
    config: Optional[APIConfig] = None,
    accessor: Optional[FilterMateAccessor] = None,
    *,
    allow_insecure: Optional[bool] = None,
) -> FastAPI:
    """Factory that builds and returns a configured FastAPI application.

    Args:
        config: Optional APIConfig. If *None*, ``APIConfig.load()`` is used.
        accessor: Optional bridge to the running FilterMate plugin. If
            *None*, an empty :class:`InMemoryAccessor` is wired — fine for
            standalone smoke tests, useless for real filtering.
        allow_insecure: Forwarded to :meth:`APIConfig.validate`. ``None``
            (default) reads the ``FILTERMATE_API_ALLOW_INSECURE`` env var.
            Set ``True`` from tests/CI that legitimately need the relaxed
            defaults (e.g. ``api_key=None`` on loopback already passes).

    Returns:
        A ready-to-serve FastAPI instance.

    Raises:
        APIConfigError: when the resolved config is remotely exploitable
            (non-loopback + no auth, or non-loopback + wildcard CORS) and
            no override is requested.
    """
    if config is None:
        config = APIConfig.load()
    if accessor is None:
        accessor = InMemoryAccessor()

    config.validate(allow_insecure=allow_insecure)

    app = FastAPI(
        title="FilterMate API",
        version=__version__,
        description="REST API for FilterMate core services.",
        lifespan=lifespan,
    )

    # Store config + accessor on app state so lifespan and routes can access them.
    app.state.config = config
    app.state.accessor = accessor

    # --- Middlewares ---
    # Starlette runs the LAST added middleware first: they are added from
    # the innermost to the outermost. Request path:
    #   loopback Host check -> CORS -> cross-site write guard -> API key
    #   -> body-size cap -> routes.

    # Body-size cap (P1-API-HARDEN), innermost: unauthenticated callers are
    # 401'd before their body is read. Override via
    # FILTERMATE_API_MAX_BODY_BYTES.
    import os as _os
    try:
        _max_body = int(
            _os.environ.get("FILTERMATE_API_MAX_BODY_BYTES")
            or _DEFAULT_MAX_BODY_BYTES
        )
    except ValueError:
        _max_body = _DEFAULT_MAX_BODY_BYTES
    app.add_middleware(BodySizeLimitMiddleware, max_body_bytes=_max_body)

    # API key auth (#28). Always installed; no-op when api_key is None/empty
    # so dev mode is still ergonomic.
    app.add_middleware(APIKeyMiddleware, api_key_hash=config.api_key_hash)

    # CSRF: a page's form post or no-cors fetch reaches the routes with no
    # pre-flight (see CrossSiteWriteGuard), key or not.
    app.add_middleware(CrossSiteWriteGuard, allowed_origins=config.cors_origins)

    # CORS, outside auth: CORSMiddleware answers browser pre-flights
    # (OPTIONS) itself — browsers never attach X-API-Key to a pre-flight,
    # so a 401 there would break every client — and adds its headers to
    # the 401 responses so a browser client can read them. No origin is
    # allowed unless configured (``cors_origins``).
    # Wildcard origin + credentials is forbidden by spec; browsers reject
    # it silently. Force-disable credentials when origin is "*" so the
    # middleware emits a coherent, browser-honoured policy instead of
    # one that silently degrades.
    cors_allow_credentials = not config.has_wildcard_cors
    if config.has_wildcard_cors:
        logger.warning(
            "CORS allow_origins=['*'] — disabling allow_credentials. "
            "Specify explicit origins to allow credentialed requests."
        )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=config.cors_origins,
        allow_credentials=cors_allow_credentials,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Loopback bind: refuse foreign Host headers (DNS rebinding), outermost.
    if config.is_loopback_only:
        app.add_middleware(LoopbackHostMiddleware)

    if not config.has_auth:
        logger.warning(
            "FilterMate API starting without api_key — auth disabled "
            "(allowed because host=%r is loopback-only).",
            config.host,
        )

    # --- Validation errors ---
    # FastAPI's default 422 echoes every rejected value back: a refused
    # NaN / Infinity cannot even be encoded (500), and a refused 500 kB
    # expression would come back whole. Keep where and why, not the value.
    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [{key: error[key] for key in ("type", "loc", "msg") if key in error} for error in exc.errors()]
        return JSONResponse(status_code=422, content={"detail": jsonable_encoder(errors)})

    @app.exception_handler(FilterRejected)
    async def _filter_rejected(request: Request, exc: FilterRejected) -> JSONResponse:
        return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content={'detail': str(exc)})

    # A layer the user protected from the agent: the same refusal as the chat and the MCP server of the plugin.
    @app.exception_handler(LayerProtected)
    async def _layer_protected(request: Request, exc: LayerProtected) -> JSONResponse:
        return JSONResponse(status_code=status.HTTP_403_FORBIDDEN, content={"detail": str(exc)},
                            headers={PROTECTED_HEADER: "protected-layer"})

    @app.exception_handler(QGISBusy)
    async def _qgis_busy(request: Request, exc: QGISBusy) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"detail": f"QGIS is busy: {exc}"},
            headers={"Retry-After": str(_BUSY_RETRY_AFTER_SECONDS)},
        )

    # ------------------------------------------------------------------
    # Routes
    # ------------------------------------------------------------------

    @app.get("/", tags=["health"])
    async def health_check() -> dict:
        """Health-check / root endpoint."""
        return {
            "status": "ok",
            "service": "FilterMate API",
            "version": __version__,
        }

    # --- Domain routers ---
    app.include_router(layers_router.router)     # GET /layers                       — issue #30
    app.include_router(filters_router.router)    # /filters/apply, /status, /undo, /redo — #29 #31 #33
    app.include_router(favorites_router.router)  # GET /favorites, POST /favorites/{id}/apply — #32
    app.include_router(export_router.router)     # POST /export — FilterMate 5
    app.include_router(map_context_router.router)  # GET /map/context — agent mode
    app.include_router(processing_router.router)  # /processing/algorithms|algorithm|run — agent mode
    app.include_router(layouts_router.router)  # /layouts, /layouts/export — agent mode
    # /map/zoom, /layers/select|visibility|add|remove, /objects/segment|similar, /open-data/search
    app.include_router(project_router.router)

    return app
