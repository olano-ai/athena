"""Photo import into the media library (ADR-0069).

Suggestions come from what Athena has already read: the latest website crawl (each page's Open
Graph image, product images and images in the page) and the latest Instagram and Facebook profiles
read through the client's connection (ADR-0068). Listing them costs nothing. Staff tick the photos
to keep and confirm the client owns or licensed them (ADR-0037); only then is each one downloaded
through the SSRF-guarded fetcher (ADR-0023), checked, re-encoded and stored like an upload.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterator
from typing import Any, Literal
from urllib.parse import urljoin, urlsplit

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from athena.db.tables import Artifact, AuditEvent, Upload, Workspace
from athena.schemas.brand import CrawlSnapshot, SocialProfile
from athena.storage import put_blob
from athena.storage.blobs import BlobTooLarge
from athena.tools.fetch import FetchBlocked, FetchFailed, SafeFetcher

Source = Literal["website", "instagram", "facebook"]
MIN_SIDE = 600  # the long side; smaller images are thumbnails or icons, not post material
MAX_SUGGESTIONS = 150
SKIP = re.compile(
    r"logo|icon|favicon|sprite|placeholder|spinner|loader|badge|avatar|pixel|blank|tracking"
    r"|\.svg(?:$|\?)|\.ico(?:$|\?)",
    re.I,
)
IMG_MD = re.compile(r"!\[([^\]]*)\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")


class PhotoSuggestion(BaseModel):
    url: str
    source: Source
    found_on: str | None = Field(default=None, description="The page or post the photo appeared on.")
    caption: str = ""
    imported: bool = False


class PhotoImportIn(BaseModel):
    urls: list[str] = Field(min_length=1, max_length=40)
    rights_attested: bool = Field(
        description="A person confirmed the client owns or licensed every photo in this batch."
    )
    shows_people: bool | None = None


class PhotoImportResult(BaseModel):
    url: str
    status: Literal["imported", "already", "skipped"]
    file_id: str | None = None
    reason: str | None = None


class PhotoImportOut(BaseModel):
    imported: int
    results: list[PhotoImportResult]


class ImportRefused(Exception):
    """The whole batch was refused; the message says why."""


def _latest(db: Session, workspace_id: uuid.UUID, kind: str) -> list[Artifact]:
    return list(
        db.scalars(
            select(Artifact)
            .where(Artifact.workspace_id == workspace_id, Artifact.kind == kind)
            .order_by(Artifact.created_at.desc())
            .limit(12)
        )
    )


def _image_urls(v: Any, inside: bool = False) -> Iterator[str]:
    """Image URLs under ``image``/``images`` keys of a product record or JSON-LD item, at any depth."""
    if isinstance(v, str):
        if inside:
            yield v
    elif isinstance(v, list):
        for x in v:  # pyright: ignore[reportUnknownVariableType]
            yield from _image_urls(x, inside)
    elif isinstance(v, dict):
        for k, x in v.items():  # pyright: ignore[reportUnknownVariableType]
            if k in ("image", "images") or inside and k in ("url", "src", "contentUrl"):
                yield from _image_urls(x, True)
            elif isinstance(x, dict | list):
                yield from _image_urls(x, False)


def usable(url: str) -> bool:
    parts = urlsplit(url)
    return parts.scheme in ("http", "https") and bool(parts.netloc) and not SKIP.search(parts.path + "?")


def website_photos(snapshot: CrawlSnapshot) -> list[PhotoSuggestion]:
    out: list[PhotoSuggestion] = []
    for page in snapshot.pages:
        found: list[tuple[str, str]] = []
        if page.og_image:
            found.append((page.og_image, page.title))
        if page.product:
            found += [(u, page.title) for u in _image_urls(page.product)]
        for item in page.jsonld:
            if str(item.get("@type", "")).lower() == "product":
                found += [(u, str(item.get("name") or page.title)) for u in _image_urls(item)]
        found += [(m.group(2), m.group(1)) for m in IMG_MD.finditer(page.markdown)]
        for raw, alt in found:
            url = urljoin(page.url, raw.strip())
            if usable(url):
                out.append(PhotoSuggestion(url=url, source="website", found_on=page.url, caption=alt[:300]))
    return out


def social_photos(profile: SocialProfile) -> list[PhotoSuggestion]:
    if not profile.read_ok or profile.platform not in ("instagram", "facebook"):
        return []
    return [
        PhotoSuggestion(
            url=p.image_url,
            source=profile.platform,  # type: ignore[arg-type]
            found_on=p.url,
            caption=p.caption[:300],
        )
        for p in profile.recent_posts
        if p.image_url and usable(p.image_url)
    ]


def suggestions(db: Session, ws: Workspace) -> list[PhotoSuggestion]:
    found: list[PhotoSuggestion] = []
    seen_platforms: set[str] = set()
    for a in _latest(db, ws.id, "SocialProfile"):  # newest first: one profile per platform
        profile = SocialProfile.model_validate(a.body)
        if profile.platform not in seen_platforms:
            seen_platforms.add(profile.platform)
            found += social_photos(profile)
    crawl = _latest(db, ws.id, "CrawlSnapshot")
    if crawl:
        found += website_photos(CrawlSnapshot.model_validate(crawl[0].body))
    imported = set(
        db.scalars(
            select(Upload.source_url).where(Upload.workspace_id == ws.id, Upload.source_url.is_not(None))
        )
    )
    out: dict[str, PhotoSuggestion] = {}
    for s in found:
        if s.url not in out:
            s.imported = s.url in imported
            out[s.url] = s
    return list(out.values())[:MAX_SUGGESTIONS]


def _filename(s: PhotoSuggestion) -> str:
    stem = urlsplit(s.url).path.rstrip("/").split("/")[-1].split(".")[0][:80]
    return f"{s.source}-{re.sub(r'[^A-Za-z0-9_-]+', '-', stem).strip('-') or 'photo'}.jpg"


def import_photos(
    db: Session, ws: Workspace, body: PhotoImportIn, actor: str, fetcher: SafeFetcher
) -> PhotoImportOut:
    from athena.api.routes_clients import _clean_image  # pyright: ignore[reportPrivateUsage]

    if not body.rights_attested:
        raise ImportRefused("Confirm the client owns or licensed these photos before importing them.")
    offered = {s.url: s for s in suggestions(db, ws)}
    results: list[PhotoImportResult] = []
    for url in dict.fromkeys(body.urls):
        s = offered.get(url)
        if s is None:
            results.append(
                PhotoImportResult(url=url, status="skipped", reason="It is not one of the suggestions.")
            )
            continue
        if s.imported:
            results.append(
                PhotoImportResult(url=url, status="already", reason="Already in the media library.")
            )
            continue
        try:
            got = fetcher.get(url)
        except (FetchBlocked, FetchFailed) as exc:
            results.append(
                PhotoImportResult(url=url, status="skipped", reason=f"Could not download it ({exc}).")
            )
            continue
        if got.status != 200:
            why = (
                "the link has expired; read the profile again"
                if got.status in (403, 410)
                else f"answered {got.status}"
            )
            results.append(
                PhotoImportResult(url=url, status="skipped", reason=f"Could not download it ({why}).")
            )
            continue
        try:
            data, mime, width, height = _clean_image(got.content)
        except Exception:  # noqa: BLE001 - not an image, or one Pillow cannot read
            results.append(
                PhotoImportResult(url=url, status="skipped", reason="It is not an image Athena can read.")
            )
            continue
        if max(width, height) < MIN_SIDE:
            results.append(
                PhotoImportResult(
                    url=url, status="skipped", reason=f"Too small for posts ({width}×{height} pixels)."
                )
            )
            continue
        try:
            blob = put_blob(db, data, mime, tenant_id=ws.tenant_id, width=width, height=height)
        except BlobTooLarge as exc:
            results.append(PhotoImportResult(url=url, status="skipped", reason=str(exc).capitalize() + "."))
            continue
        same = db.scalars(
            select(Upload).where(
                Upload.workspace_id == ws.id, Upload.purpose == "media", Upload.blob_sha256 == blob.sha256
            )
        ).first()
        if same is not None:
            same.source_url = same.source_url or url
            results.append(
                PhotoImportResult(
                    url=url, status="already", file_id=str(same.id), reason="Already in the media library."
                )
            )
            continue
        up = Upload(
            workspace_id=ws.id,
            blob_sha256=blob.sha256,
            filename=_filename(s),
            kind="image",
            mime=mime,
            size=blob.size,
            purpose="media",
            rights_attested=True,
            shows_people=body.shows_people,
            people_consent=False,  # consent belongs to the people shown, recorded separately (ADR-0024)
            tags=[f"from {s.source}"],
            source_url=url,
            uploaded_by=actor,
        )
        db.add(up)
        db.flush()
        db.add(
            AuditEvent(
                actor=actor,
                action="media.import",
                target=str(up.id),
                detail={"client": str(ws.id), "source": s.source, "url": url[:500], "rights_attested": True},
            )
        )
        results.append(PhotoImportResult(url=url, status="imported", file_id=str(up.id)))
    return PhotoImportOut(imported=sum(r.status == "imported" for r in results), results=results)
