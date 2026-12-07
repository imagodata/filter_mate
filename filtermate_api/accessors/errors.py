"""What an accessor raises instead of answering; each surface (REST routes, chat tools) words its own refusal."""

from __future__ import annotations


class FavoritesUnavailable(RuntimeError):
    """Raised when the favorites store is not (yet) ready to serve.

    P1-API-HARDEN (audit 2026-04-29): the QGIS-side FavoritesService
    can be missing entirely (plugin still booting, project not loaded
    yet, persistence layer offline) or raise ``FavoritesNotInitialized``
    on access. Routers translate this to ``503 Service Unavailable``
    with a ``Retry-After`` hint so callers don't get a silent ``[]``
    that misleads them into "no favorites configured".
    """


class FavoriteSaveError(ValueError):
    """The current filter state was not kept as a favorite; the message goes to the model or the user."""


class FavoriteNameTakenError(FavoriteSaveError):
    """A favorite already holds ``name``: pick another name (409)."""

    def __init__(self, name: str):
        super().__init__(f"A favorite named {name!r} already exists")
        self.name = name


class NoActiveFilterError(FavoriteSaveError):
    """No layer is filtered right now: nothing to keep (422)."""


class FilterRejected(ValueError):
    """An existing layer refused an attribute filter without applying it."""


class LayerProtected(Exception):
    """The call would change a layer the user protected from the agent: nothing done (HTTP 403).

    Neither a ValueError nor a FilterRejected: the routes answer those 400 themselves.
    """


# Header of that 403, which tells it apart from a 403 of the access rules (the MCP server built on the REST API).
PROTECTED_HEADER = "X-FilterMate-Refusal"
