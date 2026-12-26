"""What an accessor raises instead of answering; the tools of the chat word the refusal."""

from __future__ import annotations


class FavoritesUnavailable(RuntimeError):
    """Raised when the favorites store is not (yet) ready to serve.

    P1-API-HARDEN (audit 2026-04-29): the QGIS-side FavoritesService
    can be missing entirely (plugin still booting, project not loaded
    yet, persistence layer offline) or raise ``FavoritesNotInitialized``
    on access. The tools say so, so that the model does not get a silent
    ``[]`` that misleads it into "no favorites configured".
    """


class FavoriteSaveError(ValueError):
    """The current filter state was not kept as a favorite; the message goes to the model or the user."""


class FavoriteNameTakenError(FavoriteSaveError):
    """A favorite already holds ``name``: pick another name."""

    def __init__(self, name: str):
        super().__init__(f"A favorite named {name!r} already exists")
        self.name = name


class NoActiveFilterError(FavoriteSaveError):
    """No layer is filtered right now: nothing to keep."""


class FilterRejected(ValueError):
    """An existing layer refused an attribute filter without applying it."""


class LayerProtected(Exception):
    """The call would change a layer the user protected from the agent: nothing done.

    Neither a ValueError nor a FilterRejected: not a mistake in the arguments.
    """
