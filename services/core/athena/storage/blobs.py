"""Blob storage (ADR-0005, ADR-0051): content-addressed files in a private DigitalOcean Spaces bucket.

Every file (an uploaded brief, a client photo, a generated image) is stored once, under its SHA-256,
inside its tenant's prefix, and recorded in the ``blob`` table. Nothing is public: the browser gets a
short-lived signed URL. Without Spaces credentials (development, tests) files go to a local folder.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
import uuid
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Protocol
from urllib.parse import urlencode

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from athena.config import get_settings
from athena.db.tables import Blob

MAX_BYTES = 100 * 1024 * 1024  # 100 MB per file; video is the largest expected upload


class BlobTooLarge(ValueError):
    pass


class BlobStore(Protocol):
    def put(self, key: str, data: bytes, mime: str) -> str: ...
    def get(self, key: str) -> bytes: ...
    def signed_url(self, key: str, *, seconds: int = 900, filename: str | None = None) -> str: ...


MISSING_FILE_MESSAGE = (
    "A file this picture needs is missing from file storage: it was stored before file storage was set "
    "up and lost when the app was redeployed. Nothing was spent. To fix it: press Try again first "
    "(Athena now fetches a lost logo again by itself); if it fails again, press Use another photo, or "
    "upload the client's photo again on the client page under Files and then try again."
)


def readable_error(message: str | None) -> str | None:
    """A step's stored error for staff: the storage provider's raw "NoSuchKey" text (from runs made before
    missing files were explained) becomes a message that says what to do."""
    if message and ("NoSuchKey" in message or "GetObject operation" in message):
        return MISSING_FILE_MESSAGE
    return message


class BlobMissing(FileNotFoundError):
    """The database knows the file but the store has no object for it: usually a file uploaded while
    the dev app kept files in the container (before Spaces was set up), lost on a redeploy."""

    def __init__(self, key: str) -> None:
        super().__init__(f"no stored object for {key}")
        self.key = key


def blob_key(tenant_id: uuid.UUID, sha256_hex: str) -> str:
    return f"{tenant_id}/blobs/{sha256_hex[:2]}/{sha256_hex}"


@dataclass
class LocalStore:
    """Files under a folder: development, tests, and the dev app until the Spaces key is set."""

    root: Path

    def put(self, key: str, data: bytes, mime: str) -> str:
        path = self.root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.write_bytes(data)
        return f"local://{key}"

    def get(self, key: str) -> bytes:
        try:
            return (self.root / key).read_bytes()
        except FileNotFoundError:
            raise BlobMissing(key) from None

    def signed_url(self, key: str, *, seconds: int = 900, filename: str | None = None) -> str:
        """A link the API serves (GET /api/blob), signed and short-lived like a Spaces link."""
        expires = int(time.time()) + seconds
        query = {"key": key, "exp": str(expires), "sig": local_signature(key, expires)}
        if filename:
            query["name"] = filename
        return "/api/blob?" + urlencode(query)


_LOCAL_SIGNING_KEY = secrets.token_bytes(32)  # per process: links die with the container, like its files


def local_signature(key: str, expires: int) -> str:
    return hmac.new(_LOCAL_SIGNING_KEY, f"{key}|{expires}".encode(), hashlib.sha256).hexdigest()


def check_local_signature(key: str, expires: int, signature: str) -> bool:
    return expires >= time.time() and hmac.compare_digest(local_signature(key, expires), signature)


@dataclass
class SpacesStore:
    """A private Spaces bucket through the S3 API. The bucket is created by ``ensure_bucket``."""

    bucket: str
    region: str
    key_id: str
    secret: str

    @property
    def endpoint(self) -> str:
        return f"https://{self.region}.digitaloceanspaces.com"

    def client(self):  # noqa: ANN201 (boto3 client types are optional stubs)
        import boto3

        return boto3.client(
            "s3",
            region_name=self.region,
            endpoint_url=self.endpoint,
            aws_access_key_id=self.key_id,
            aws_secret_access_key=self.secret,
        )

    def put(self, key: str, data: bytes, mime: str) -> str:
        self.client().put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=mime, ACL="private")
        return f"spaces://{self.bucket}/{key}"

    def get(self, key: str) -> bytes:
        from botocore.exceptions import ClientError

        try:
            return self.client().get_object(Bucket=self.bucket, Key=key)["Body"].read()
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in ("NoSuchKey", "404", "NotFound"):
                raise BlobMissing(key) from None
            raise

    def signed_url(self, key: str, *, seconds: int = 900, filename: str | None = None) -> str:
        params: dict[str, str] = {"Bucket": self.bucket, "Key": key}
        if filename:
            params["ResponseContentDisposition"] = f'inline; filename="{filename}"'
        return self.client().generate_presigned_url("get_object", Params=params, ExpiresIn=seconds)

    def ensure_bucket(self) -> bool:
        """Create the private bucket if it does not exist. Returns True if it was created."""
        from botocore.exceptions import ClientError

        s3 = self.client()
        try:
            s3.head_bucket(Bucket=self.bucket)
            return False
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") not in ("404", "NoSuchBucket", "NotFound"):
                raise
        s3.create_bucket(Bucket=self.bucket, ACL="private")
        return True


@lru_cache
def get_store() -> BlobStore:
    s = get_settings()
    if s.spaces_key and s.spaces_secret:
        return SpacesStore(
            bucket=s.spaces_bucket, region=s.spaces_region, key_id=s.spaces_key, secret=s.spaces_secret
        )
    return LocalStore(Path(s.local_blob_dir))


@dataclass(frozen=True)
class StoredBlob:
    sha256: bytes
    key: str
    uri: str
    mime: str
    size: int

    @property
    def hex(self) -> str:
        return self.sha256.hex()


def put_blob(
    session: Session,
    data: bytes,
    mime: str,
    *,
    tenant_id: uuid.UUID | None = None,
    store: BlobStore | None = None,
    width: int | None = None,
    height: int | None = None,
    duration_ms: int | None = None,
) -> StoredBlob:
    """Store a file once by its content and record it. Storing the same bytes again is a no-op."""
    if len(data) > MAX_BYTES:
        raise BlobTooLarge(f"files are limited to {MAX_BYTES // (1024 * 1024)} MB")
    tenant = tenant_id or uuid.UUID(get_settings().tenant_id)
    digest = hashlib.sha256(data).digest()
    key = blob_key(tenant, digest.hex())
    uri = (store or get_store()).put(key, data, mime)
    session.execute(
        insert(Blob)
        .values(
            sha256=digest,
            tenant_id=tenant,
            mime=mime,
            bytes=len(data),
            width=width,
            height=height,
            duration_ms=duration_ms,
            storage_uri=uri,
        )
        .on_conflict_do_nothing(index_elements=[Blob.sha256])
    )
    return StoredBlob(sha256=digest, key=key, uri=uri, mime=mime, size=len(data))
