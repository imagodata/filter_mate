"""GET /favorites, POST /favorites and POST /favorites/{id}/apply — issue #32.

Endpoints that surface the FilterMate favorites store to external
clients (Narractive): reads, applying a favorite, and keeping the
current filter as a favorite (the agent's save_favorite).
"""

from __future__ import annotations

from typing import Dict, List

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field

from ...accessors import (
    Favorite,
    FavoriteNameTakenError,
    FavoriteSaveError,
    FavoritesUnavailable,
    FilterMateAccessor,
    HistoryStep,
    NoActiveFilterError,
)
from .filters import active_filters_after_change

router = APIRouter(prefix="/favorites", tags=["favorites"])

# P1-API-HARDEN (audit 2026-04-29): the plugin can come up before its
# favorites store is fully wired (project not loaded, persistence layer
# offline). Tell clients to retry rather than letting them silently
# treat "not ready" as "no favorites configured". 30s is the empirical
# warm-up budget for a typical QGIS startup.
_FAVORITES_RETRY_AFTER_SECONDS = 30


def _accessor(request: Request) -> FilterMateAccessor:
    accessor: FilterMateAccessor = request.app.state.accessor
    return accessor


def _favorites_unavailable_response() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Favorites store not ready",
        headers={"Retry-After": str(_FAVORITES_RETRY_AFTER_SECONDS)},
    )


@router.get("", response_model=List[Favorite])
def list_favorites(request: Request) -> List[Favorite]:
    """Return every favorite the FilterMate session knows about."""
    try:
        return _accessor(request).list_favorites()
    except FavoritesUnavailable:
        raise _favorites_unavailable_response()


class SaveFavoriteRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200, description="Name under which the current filter is kept")
    description: str = Field(default="", max_length=500, description="What the favorite keeps, in a few words")


@router.post("", response_model=Favorite, status_code=status.HTTP_201_CREATED)
def save_favorite(body: SaveFavoriteRequest, request: Request) -> Favorite:
    """Keep the current filter state as a favorite called ``body.name``."""
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="A name is needed")
    accessor = _accessor(request)
    try:
        return accessor.save_favorite(name, description=body.description)
    except FavoriteNameTakenError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except (NoActiveFilterError, FavoriteSaveError) as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except FavoritesUnavailable:
        raise _favorites_unavailable_response()


class ApplyFavoriteResponse(BaseModel):
    status: str = "ok"
    step: HistoryStep
    active_filters: Dict[str, str] = Field(default_factory=dict)


@router.post("/{favorite_id}/apply", response_model=ApplyFavoriteResponse)
def apply_favorite(favorite_id: str, request: Request) -> ApplyFavoriteResponse:
    """Apply the favorite identified by ``favorite_id``."""
    accessor = _accessor(request)
    try:
        step = accessor.apply_favorite(favorite_id)
    except FavoritesUnavailable:
        raise _favorites_unavailable_response()
    if step is None:
        # P1-API-HARDEN: don't echo the user-supplied id back into the
        # error body — clients already have it from the URL, and a
        # static message removes a tiny reflected-input surface.
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Favorite not found or has no target layer",
        )
    return ApplyFavoriteResponse(
        step=step,
        active_filters=active_filters_after_change(accessor),
    )
