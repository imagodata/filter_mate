"""
The REST surface of FilterMate: a FastAPI application on a ``FilterMateAccessor``.

* ``factory``: ``create_app`` builds the application (middlewares, answers to the errors, routes).
* ``middleware``, ``auth``: what stands between a request and the routes.
* ``routers``: the routes.

``uvicorn filtermate_api.server:app`` serves ``app``, built on first use.
"""

from .factory import create_app

__all__ = ["create_app"]


def __getattr__(name: str):
    """``app``, built on first use — ``uvicorn filtermate_api.server:app``.

    Built at import, it validated the configuration there: an insecure
    config.json made ``create_app`` itself impossible to import.
    """
    if name == "app":
        globals()["app"] = create_app()
        return globals()["app"]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
