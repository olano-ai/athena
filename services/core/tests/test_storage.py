import hashlib
import uuid
from pathlib import Path

import pytest
from botocore.stub import ANY, Stubber
from sqlalchemy import func, select

from athena.db.engine import get_sessionmaker
from athena.db.tables import Blob
from athena.storage.blobs import BlobTooLarge, LocalStore, SpacesStore, blob_key, put_blob


def test_blobs_are_stored_once_by_content(tmp_path: Path) -> None:
    store = LocalStore(tmp_path)
    data = b"%PDF-1.7 fake brief " + uuid.uuid4().bytes
    with get_sessionmaker().begin() as s:
        a = put_blob(s, data, "application/pdf", store=store)
        b = put_blob(s, data, "application/pdf", store=store)
        assert a.sha256 == b.sha256 == hashlib.sha256(data).digest()
        assert s.scalar(select(func.count()).select_from(Blob).where(Blob.sha256 == a.sha256)) == 1
    assert store.get(a.key) == data
    assert a.key.endswith(f"/blobs/{a.hex[:2]}/{a.hex}")


def test_large_files_are_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("athena.storage.blobs.MAX_BYTES", 10)
    with pytest.raises(BlobTooLarge), get_sessionmaker().begin() as s:
        put_blob(s, b"x" * 11, "image/jpeg", store=LocalStore(tmp_path))


def test_spaces_store_puts_privately_and_signs_urls() -> None:
    store = SpacesStore(bucket="athena-test", region="sgp1", key_id="AKIAFAKE", secret="fake-secret")
    client = store.client()
    stub = Stubber(client)
    stub.add_response(
        "put_object",
        {},
        {
            "Bucket": "athena-test",
            "Key": "t/blobs/ab/abc",
            "Body": ANY,
            "ContentType": "image/png",
            "ACL": "private",
        },
    )
    stub.add_client_error("head_bucket", service_error_code="404", http_status_code=404)
    stub.add_response("create_bucket", {}, {"Bucket": "athena-test", "ACL": "private"})
    store.client = lambda: client  # type: ignore[method-assign]
    with stub:
        assert store.put("t/blobs/ab/abc", b"png", "image/png") == "spaces://athena-test/t/blobs/ab/abc"
        assert store.ensure_bucket() is True
    url = store.signed_url("t/blobs/ab/abc", seconds=60, filename="photo.png")
    assert (
        url.startswith("https://athena-test.sgp1.digitaloceanspaces.com/")
        or "sgp1.digitaloceanspaces.com" in url
    )
    assert "Signature=" in url or "X-Amz-Signature=" in url


def test_keys_are_tenant_scoped() -> None:
    t = uuid.uuid4()
    assert blob_key(t, "ab" + "0" * 62).startswith(f"{t}/blobs/ab/")
