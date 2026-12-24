"""A file the database knows but the store lost (e.g. uploaded before Spaces was set up)."""

import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from botocore.exceptions import ClientError

from athena.steps import production
from athena.storage import blobs
from athena.storage.blobs import BlobMissing, LocalStore, SpacesStore


def test_local_and_spaces_stores_raise_blob_missing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(BlobMissing):
        LocalStore(tmp_path).get("t/blobs/ab/abc")

    class Client:
        def get_object(self, **_: object) -> None:
            raise ClientError({"Error": {"Code": "NoSuchKey", "Message": "None"}}, "GetObject")

    store = SpacesStore("b", "sgp1", "k", "s")
    monkeypatch.setattr(SpacesStore, "client", lambda self: Client())
    with pytest.raises(BlobMissing) as exc:
        store.get("t/blobs/ab/abc")
    assert isinstance(exc.value, FileNotFoundError)  # existing handlers keep working


def test_a_missing_file_stops_the_picture_with_a_message_staff_can_act_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(blobs, "get_store", lambda: LocalStore(tmp_path))
    monkeypatch.setattr(production, "get_store", lambda: LocalStore(tmp_path))
    ctx = SimpleNamespace(tenant_id=uuid.uuid4())
    with pytest.raises(production.ProductionError) as exc:
        production._blob(ctx, "ab" * 32, "A reference photo (croissant box)", "Upload it again.")  # pyright: ignore[reportPrivateUsage]
    text = str(exc.value)
    assert "A reference photo (croissant box) is missing from file storage" in text
    assert "Nothing was made or spent" in text and "Upload it again." in text
    assert "NoSuchKey" not in text


def test_a_lost_logo_is_fetched_again_and_otherwise_says_how_to_fix_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import io

    import httpx
    from PIL import Image

    from athena.artifacts import NewArtifact, write_artifact
    from athena.config import get_settings
    from athena.db.engine import get_sessionmaker
    from athena.db.tables import Workspace
    from athena.steps import brand_library as bl
    from athena.tools.fetch import SafeFetcher

    store = LocalStore(tmp_path)
    monkeypatch.setattr(blobs, "get_store", lambda: store)
    monkeypatch.setattr(production, "get_store", lambda: store)
    buf = io.BytesIO()
    Image.new("RGBA", (120, 40), "#c08040").save(buf, "PNG")
    logo_png = buf.getvalue()
    asked: list[str] = []

    def site(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.path)
        if request.url.path == "/logo.png":
            return httpx.Response(200, content=logo_png, headers={"content-type": "image/png"})
        return httpx.Response(404)

    monkeypatch.setattr(
        bl,
        "fetcher",
        lambda: SafeFetcher(resolver=lambda h, p: ["93.184.216.34"], transport=httpx.MockTransport(site)),
    )
    tenant = uuid.UUID(get_settings().tenant_id)
    with get_sessionmaker().begin() as s:
        ws = Workspace(tenant_id=tenant, name=f"Lost Logo Bakery {uuid.uuid4().hex[:6]}")
        s.add(ws)
        s.flush()
        kit = {
            "colours": [],
            "fonts": [],
            "logo": {
                "source_url": "https://bakery.example/logo.png",
                "blob_sha256": "cd" * 32,
                "mime": "image/png",
            },
        }
        write_artifact(
            s,
            NewArtifact(kind="BrandKit", body=kit, lineage_id=None),
            tenant_id=tenant,
            producer="test",
            workspace_id=ws.id,
        )
        ws_id = ws.id
    ctx = SimpleNamespace(tenant_id=tenant, workspace_id=ws_id, sessions=get_sessionmaker())

    data, mime = production._logo(ctx, "cd" * 32, "image/png")  # pyright: ignore[reportPrivateUsage]
    assert data == logo_png and mime == "image/png" and asked == ["/logo.png"]  # fetched again, not failed

    asked.clear()
    monkeypatch.setattr(
        bl,
        "fetcher",
        lambda: SafeFetcher(
            resolver=lambda h, p: ["93.184.216.34"],
            transport=httpx.MockTransport(lambda r: httpx.Response(404)),
        ),
    )
    with pytest.raises(production.ProductionError) as exc:
        production._logo(ctx, "cd" * 32, "image/png")  # pyright: ignore[reportPrivateUsage]
    text = str(exc.value)
    assert "Try again" in text and "Files" in text and "logo" in text  # says exactly what to do
