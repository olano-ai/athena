"""Photo import into the media library (ADR-0069): suggestions, then the photos staff pick."""

from __future__ import annotations

from collections.abc import Callable

from fastapi import APIRouter, HTTPException, status

from athena import media_import
from athena.api.deps import DbSession, SignedIn, actor_label
from athena.api.routes_clients import find_client
from athena.media_import import PhotoImportIn, PhotoImportOut, PhotoSuggestion
from athena.tools.fetch import SafeFetcher

router = APIRouter(prefix="/api", tags=["media"])
fetcher: Callable[[], SafeFetcher] = SafeFetcher  # a seam for tests


@router.get("/clients/{client_id}/media/suggestions", response_model=list[PhotoSuggestion])
def photo_suggestions(client_id: str, db: DbSession, _: SignedIn) -> list[PhotoSuggestion]:
    """Photos seen on the client's website and its connected Instagram and Facebook. Costs nothing."""
    return media_import.suggestions(db, find_client(db, client_id))


@router.post("/clients/{client_id}/media/import", response_model=PhotoImportOut)
def import_photos(client_id: str, body: PhotoImportIn, db: DbSession, who: SignedIn) -> PhotoImportOut:
    """Download the photos staff ticked into the media library, after the rights confirmation.

    A plain def, so FastAPI runs it in a worker thread: downloading never blocks the event loop.
    """
    ws = find_client(db, client_id)
    try:
        return media_import.import_photos(db, ws, body, actor_label(who), fetcher())
    except media_import.ImportRefused as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
