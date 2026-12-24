"""Where a social profile is read from (ADR-0068): Meta's Graph API first, Firecrawl after.

In order: the client's own Meta connection (ADR-0043), which reads its Instagram and Facebook in
full; then the agency's Instagram research account, which reads any business or creator Instagram
account through Business Discovery, so no client has to connect for its profile or its
competitors to be read. When neither covers a profile, the caller falls back to Firecrawl, which
refuses social networks and says so. Tokens are handed only to the Graph reader (ADR-0028).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from athena.db.tables import ChannelConnection
from athena.schemas.brand import Platform, SocialProfile
from athena.secrets.crypto import SecretsUnavailable, unseal
from athena.secrets.providers import master_key, resolve
from athena.tools.meta_read import MetaReader, MetaReadError

reader_factory: Callable[[str], MetaReader] = MetaReader  # a seam for tests


def connection_aad(workspace_id: uuid.UUID) -> bytes:
    """The associated data the connection's token is sealed with (ADR-0028)."""
    return f"athena:channel_connection:{workspace_id}:meta".encode()


@dataclass(frozen=True)
class MetaSource:
    reader: MetaReader
    page_id: str | None
    ig_user_id: str | None
    agency: bool = False  # the agency's research account: Business Discovery only, never Facebook


def meta_source(session: Session, workspace_id: uuid.UUID) -> MetaSource | None:
    """The client's Meta connection, ready to read, or None when there is none to use."""
    c = session.get(ChannelConnection, (workspace_id, "meta"))
    if c is None:
        return None
    try:
        token = unseal(master_key(), c.token_sealed, connection_aad(workspace_id))
    except SecretsUnavailable:
        return None
    return MetaSource(reader_factory(token), c.page_id, c.ig_user_id)


def research_source(session: Session) -> MetaSource | None:
    """The agency's Instagram research account (provider ``meta_research``), when one is set."""
    found = resolve(session, "meta_research")
    if found is None:
        return None
    reader = reader_factory(found.value.get_secret_value())
    try:
        ig = reader.own_instagram_id()
    except MetaReadError:
        return None
    return MetaSource(reader, None, ig, agency=True)


def sources(session: Session, workspace_id: uuid.UUID) -> list[MetaSource]:
    """The Graph sources to try, in order: the client's connection, then the agency account."""
    return [s for s in (meta_source(session, workspace_id), research_source(session)) if s is not None]


def _same(a: str, b: str) -> bool:
    return a.strip().lstrip("@").strip("/").lower() == b.strip().lstrip("@").strip("/").lower()


def _unread(platform: Platform, handle: str, url: str, note: str) -> SocialProfile:
    return SocialProfile(
        platform=platform,
        handle=handle,
        url=url,
        read_ok=False,
        note=note[:400],
        checked_at=datetime.now(UTC).date().isoformat(),
    )


def _own(src: MetaSource, platform: Platform, handle: str, url: str) -> SocialProfile | None:
    try:
        if platform == "instagram" and src.ig_user_id:
            if src.agency:
                return src.reader.discover(src.ig_user_id, handle)
            mine = src.reader.instagram(src.ig_user_id)
            if not handle or _same(mine.handle, handle):
                return mine
            return src.reader.discover(src.ig_user_id, handle)
        if platform == "facebook" and src.page_id and not src.agency:
            return src.reader.facebook(src.page_id)
    except MetaReadError as exc:
        how = "the agency's research account" if src.agency else "the connected account"
        return _unread(platform, handle, url, f"Not read through {how}: {exc}")
    return None


def _competitor(src: MetaSource, platform: Platform, handle: str, url: str) -> SocialProfile | None:
    if platform != "instagram" or not src.ig_user_id:
        return None
    try:
        return src.reader.discover(src.ig_user_id, handle)
    except MetaReadError as exc:
        return _unread(
            platform,
            handle,
            url,
            f"Not read through Business Discovery: {exc} It works for business and creator "
            "accounts only; add this competitor's posts by hand otherwise.",
        )


def _first(
    srcs: MetaSource | list[MetaSource],
    read: Callable[[MetaSource, Platform, str, str], SocialProfile | None],
    platform: Platform,
    handle: str,
    url: str,
) -> SocialProfile | None:
    """The first source's read that worked; failing that, the first one's reason."""
    failed: SocialProfile | None = None
    for src in srcs if isinstance(srcs, list) else [srcs]:
        got = read(src, platform, handle, url)
        if got is not None and got.read_ok:
            return got
        failed = failed or got
    return failed


def read_own(
    srcs: MetaSource | list[MetaSource], platform: Platform, handle: str, url: str
) -> SocialProfile | None:
    """The client's own profile through Meta; None when no source covers the platform."""
    return _first(srcs, _own, platform, handle, url)


def read_competitor(
    srcs: MetaSource | list[MetaSource], platform: Platform, handle: str, url: str
) -> SocialProfile | None:
    """A competitor's Instagram through Business Discovery; None when no source can read it."""
    return _first(srcs, _competitor, platform, handle, url)
