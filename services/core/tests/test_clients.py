"""Clients and their files (ADR-0032, ADR-0054)."""

import io
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import text

from athena.api.app import create_app
from athena.config import get_settings
from athena.db.engine import get_engine
from athena.storage.blobs import get_store
from tests.conftest import ADMIN, PASSWORD
from tests.test_documents import _eml, _pptx

# Only clients created through the API have created_by; ledger tests' workspaces do not.
API_WS = "SELECT id FROM workspace WHERE created_by IS NOT NULL"
API_ART = f"SELECT artifact_id FROM artifact WHERE workspace_id IN ({API_WS})"
API_RUN = f"SELECT id FROM pipeline_run WHERE workspace_id IN ({API_WS})"
API_THREAD = f"SELECT id FROM assistant_thread WHERE workspace_id IN ({API_WS}) OR workspace_id IS NULL"
CLEAN = [
    f"DELETE FROM assistant_message WHERE thread_id IN ({API_THREAD})",
    f"DELETE FROM assistant_thread WHERE id IN ({API_THREAD})",
    "DELETE FROM brand_library",
    "DELETE FROM campaign_asset",
    "DELETE FROM revision_round",
    "DELETE FROM campaign_month",
    "DELETE FROM studio_job",
    "UPDATE usage_event SET campaign_id = NULL WHERE campaign_id IS NOT NULL",
    "DELETE FROM campaign",
    f"DELETE FROM artifact_input WHERE artifact_id IN ({API_ART})",
    f"DELETE FROM provenance WHERE artifact_id IN ({API_ART})",
    f"DELETE FROM artifact WHERE workspace_id IN ({API_WS})",
    f"DELETE FROM usage_event WHERE workspace_id IN ({API_WS})",
    f"DELETE FROM budget WHERE workspace_id IN ({API_WS})",
    f"DELETE FROM run_event WHERE run_id IN ({API_RUN})",
    f"DELETE FROM step_run WHERE run_id IN ({API_RUN})",
    f"DELETE FROM work_item WHERE run_id IN ({API_RUN})",
    f"DELETE FROM pipeline_run WHERE workspace_id IN ({API_WS})",
    "DELETE FROM upload",
    "DELETE FROM audit_event",
    "DELETE FROM assistant_preference",
    "DELETE FROM workspace WHERE created_by IS NOT NULL",
]


def clean_api_clients() -> None:
    with get_engine().begin() as conn:
        for stmt in CLEAN:
            conn.execute(text(stmt))


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("ATHENA_LOCAL_BLOB_DIR", str(tmp_path))
    monkeypatch.delenv("ATHENA_SPACES_KEY", raising=False)
    get_settings.cache_clear()
    get_store.cache_clear()
    clean_api_clients()
    c = TestClient(create_app())
    c.post("/api/auth/login", json={"username": ADMIN, "password": PASSWORD})
    yield c
    get_settings.cache_clear()
    get_store.cache_clear()


def _new(c: TestClient, name: str = "Kampong Crumb") -> dict:  # type: ignore[type-arg]
    r = c.post(
        "/api/clients",
        json={"name": name, "website_url": "https://kampongcrumb.example", "instagram": "@kampongcrumb"},
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_create_list_update_and_duplicates(client: TestClient) -> None:
    k = _new(client)
    assert (
        k["round_allowance"] == 2
        and k["round_outcome"] == "billable"
        and k["created_by"] == "ada@agency.example (Ada)"
    )
    assert client.post("/api/clients", json={"name": "kampong crumb"}).status_code == 409
    assert client.post("/api/clients", json={"name": "Bad", "website_url": "ftp://x"}).status_code == 422
    names = [c["name"] for c in client.get("/api/clients").json()]
    assert "Kampong Crumb" in names
    upd = client.patch(
        f"/api/clients/{k['id']}", json={"round_allowance": 3, "round_outcome": "include"}
    ).json()
    assert upd["round_allowance"] == 3 and upd["round_outcome"] == "include"
    client.patch(f"/api/clients/{k['id']}", json={"archived": True})
    assert "Kampong Crumb" not in [c["name"] for c in client.get("/api/clients").json()]
    assert client.get("/api/clients/not-a-uuid").status_code == 404


def test_brief_attachments_are_read_with_references(client: TestClient) -> None:
    k = _new(client, "Brief Co")
    r = client.post(
        f"/api/clients/{k['id']}/files",
        data={"purpose": "brief"},
        files={"file": ("CNY deck.pptx", _pptx(), "application/octet-stream")},
    )
    assert r.status_code == 201, r.text
    f = r.json()
    assert (
        f["kind"] == "pptx"
        and f["refs"] == ["PowerPoint slide 1", "PowerPoint slide 2"]
        and "$58" in f["preview"]
    )
    e = client.post(
        f"/api/clients/{k['id']}/files",
        data={"purpose": "feedback"},
        files={"file": ("Re plan.eml", _eml(), "message/rfc822")},
    ).json()
    assert e["kind"] == "email" and e["refs"][0] == "Email"
    listed = client.get(f"/api/clients/{k['id']}/files?purpose=brief").json()
    assert [x["filename"] for x in listed] == ["CNY deck.pptx"]
    assert client.get(f"/api/clients/{k['id']}").json()["files"] == 2
    url = client.get(f"/api/files/{f['id']}/url").json()
    assert url["expires_in"] == 900 and url["url"]
    assert client.delete(f"/api/files/{f['id']}").status_code == 204


def _jpeg_with_gps() -> bytes:
    img = Image.new("RGB", (40, 30), (200, 120, 40))
    exif = Image.Exif()
    exif[0x8825] = {2: (1.0, 17.0, 0.0)}  # GPS info: where the photo was taken
    exif[0x010F] = "SecretCam"
    buf = io.BytesIO()
    img.save(buf, "JPEG", exif=exif)
    return buf.getvalue()


def test_media_needs_rights_and_loses_hidden_metadata(client: TestClient, tmp_path: Path) -> None:
    k = _new(client, "Media Co")
    photo = _jpeg_with_gps()
    assert b"SecretCam" in photo
    r = client.post(
        f"/api/clients/{k['id']}/files",
        data={"purpose": "media"},
        files={"file": ("shop.jpg", photo, "image/jpeg")},
    )
    assert r.status_code == 422 and "owns or licensed" in r.json()["detail"]
    r = client.post(
        f"/api/clients/{k['id']}/files",
        data={"purpose": "media", "rights_attested": "true", "shows_people": "false"},
        files={"file": ("shop.jpg", photo, "image/jpeg")},
    )
    assert r.status_code == 201 and r.json()["mime"] == "image/jpeg"
    stored = list(tmp_path.rglob("*/blobs/*/*"))
    assert stored and all(b"SecretCam" not in p.read_bytes() for p in stored)
    with Image.open(stored[0]) as im:
        assert 0x8825 not in im.getexif()

    # The media library: describe the photo for the planner (ADR-0037).
    fid = r.json()["id"]
    assert r.json()["thumb_url"]
    upd = client.patch(
        f"/api/files/{fid}", json={"tags": ["Shopfront", " outlet ", "shopfront"], "offering": "CNY Hamper"}
    )
    assert upd.status_code == 200 and upd.json()["tags"] == ["outlet", "shopfront"]
    assert upd.json()["offering"] == "CNY Hamper"
    assert client.patch(f"/api/files/{fid}", json={"rights_attested": False}).status_code == 422
    listed = client.get(f"/api/clients/{k['id']}/files?purpose=media").json()
    assert listed[0]["tags"] == ["outlet", "shopfront"] and listed[0]["thumb_url"]

    # Without Spaces, the API serves files itself through signed, short-lived links.
    thumb = client.get(listed[0]["thumb_url"])
    assert thumb.status_code == 200 and thumb.headers["content-type"] == "image/jpeg"
    assert client.get(listed[0]["thumb_url"].replace("sig=", "sig=0")).status_code == 404


def test_unsupported_files_and_auth(client: TestClient) -> None:
    k = _new(client, "Odd Co")
    r = client.post(
        f"/api/clients/{k['id']}/files",
        data={"purpose": "brief"},
        files={"file": ("x.bin", b"\x00\x01\xff\xfe", "application/pdf")},
    )
    assert r.status_code == 415 and "Upload a PDF" in r.json()["detail"]
    assert TestClient(create_app()).get("/api/clients").status_code == 401


def test_overview_says_what_each_client_needs(client: TestClient) -> None:
    k = _new(client, "Overview Bakery")
    o = client.get("/api/overview").json()
    row = next(r for r in o["clients"] if r["id"] == k["id"])
    assert row["needs"] == ["Build the brand library"] and row["tone"] == "action"
    assert row["initial"] == "O" and row["month_spend_usd"] == 0 and row["month_budget_usd"] is None
    assert o["need_you"] >= 1 and o["month"]


def test_an_avif_photo_is_stored_as_png_and_old_misfiled_ones_are_repaired(client: TestClient) -> None:
    """Saved-from-the-web photos are often AVIF. They upload as images (PNG for the image models),
    and AVIFs uploaded before the fix, filed as videos, are repaired when the files are listed."""
    from tests.test_documents import _avif

    k = _new(client, "Gentle Monster")
    r = client.post(
        f"/api/clients/{k['id']}/files",
        files={"file": ("gentle-monster-intelligence-photo10.avif", _avif(), "image/avif")},
        data={"purpose": "media", "rights_attested": "true"},
    )
    assert r.status_code == 201, r.text
    f = r.json()
    assert (f["kind"], f["mime"], f["filename"]) == (
        "image",
        "image/png",
        "gentle-monster-intelligence-photo10.png",
    )

    # One uploaded before the fix: stored as a "video" with the AVIF bytes.
    import uuid

    from athena.config import get_settings
    from athena.db.engine import get_sessionmaker
    from athena.db.tables import Upload
    from athena.storage.blobs import put_blob

    with get_sessionmaker().begin() as s:
        blob = put_blob(s, _avif(), "video/mp4", tenant_id=uuid.UUID(get_settings().tenant_id))
        up = Upload(
            workspace_id=uuid.UUID(k["id"]),
            blob_sha256=blob.sha256,
            filename="gentle-monster-photo3.avif",
            kind="video",
            mime="video/mp4",
            size=blob.size,
            purpose="media",
            rights_attested=True,
            uploaded_by="t",
        )
        s.add(up)
        s.flush()
        old_id = str(up.id)
    files = {x["id"]: x for x in client.get(f"/api/clients/{k['id']}/files").json()}
    assert (files[old_id]["kind"], files[old_id]["mime"], files[old_id]["filename"]) == (
        "image",
        "image/png",
        "gentle-monster-photo3.png",
    )
    assert files[old_id]["thumb_url"]  # now it shows as a picture
