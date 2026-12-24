"""Files attached in the assistant panel (ADR-0035, ADR-0023).

    kind, mime, data, text = classify(data, filename, content_type)

Any file can be attached. The type comes from the bytes; the browser's claim only decides between
audio and video for containers that hold either. What Athena can read (PDF, PowerPoint, Word, email,
text) goes to the model as quoted untrusted data; images go to the model as images; audio, video
and anything else are kept and shown, and the model is told it cannot open them.
"""

from __future__ import annotations

import io
from typing import Literal

from athena.ingest.documents import MIME, UnsupportedFile, read_document

Kind = Literal["image", "audio", "video", "document", "file"]

MAX_TEXT_CHARS = 20_000  # per file, into the model's context
MAX_IMAGES_TO_MODEL = 4
MODEL_IMAGE_SIDE = 1568  # providers downscale beyond this anyway; smaller requests, same answer
TEXT_MIMES = {"text/csv", "text/markdown", "application/json", "text/html", "text/xml", "application/xml"}


def _audio_mime(data: bytes, content_type: str) -> str | None:
    """An audio MIME type if the bytes are audio, else None."""
    head = data[:12]
    if head.startswith(b"ID3") or (len(head) > 1 and head[0] == 0xFF and head[1] in (0xFB, 0xF3, 0xF2)):
        return "audio/mpeg"
    if len(head) > 1 and head[0] == 0xFF and head[1] in (0xF1, 0xF9):
        return "audio/aac"
    if head[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "audio/wav"
    if head.startswith(b"fLaC"):
        return "audio/flac"
    if head.startswith(b"OggS") and not content_type.startswith("video/"):
        return "audio/ogg"
    if data[4:8] == b"ftyp" and (data[8:11] in (b"M4A", b"M4B") or content_type.startswith("audio/")):
        return "audio/mp4"
    if head.startswith(b"\x1aE\xdf\xa3") and content_type.startswith("audio/"):
        return "audio/webm"  # what browsers record voice notes as
    return None


def _video_mime(data: bytes, content_type: str) -> str:
    if data[:4] == b"\x1aE\xdf\xa3":
        return "video/webm"
    if data[:4] == b"OggS":
        return "video/ogg"
    if data[8:10] == b"qt":
        return "video/quicktime"
    return "video/mp4"


def classify(data: bytes, filename: str, content_type: str = "") -> tuple[Kind, str, bytes, str | None]:
    """The attachment's kind, the MIME type to store and serve it as, its bytes and its readable text.

    The stored MIME type never comes from the browser alone, so a file cannot be served as HTML.
    Images are re-encoded to drop hidden metadata.
    """
    ct = (content_type or "").lower()
    audio = _audio_mime(data, ct)
    if audio:
        return "audio", audio, data, None
    try:
        doc, segments = read_document(data, filename)
    except UnsupportedFile:
        return "file", "application/octet-stream", data, None
    if doc == "image":
        from athena.api.routes_clients import _clean_image  # pyright: ignore[reportPrivateUsage]

        cleaned, mime, _w, _h = _clean_image(data)
        return "image", mime, cleaned, None
    if doc == "video":
        return "video", _video_mime(data, ct), data, None
    text = "\n\n".join(f"[{s.ref}] {s.text}" if len(segments) > 1 else s.text for s in segments)
    mime = MIME[doc]
    if doc == "text":
        mime = ct if ct in TEXT_MIMES else "text/plain"
        if mime in ("text/html", "text/xml", "application/xml"):
            mime = "text/plain"  # shown as text, never rendered
    return "document", mime, data, text[:MAX_TEXT_CHARS] or None


def for_model(data: bytes) -> tuple[bytes, str]:
    """A smaller copy of an image for the model."""
    from PIL import Image

    with Image.open(io.BytesIO(data)) as im:
        im.thumbnail((MODEL_IMAGE_SIDE, MODEL_IMAGE_SIDE), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        if im.mode in ("RGBA", "LA", "P"):
            im.save(out, "PNG", optimize=True)
            return out.getvalue(), "image/png"
        im.convert("RGB").save(out, "JPEG", quality=85)
        return out.getvalue(), "image/jpeg"


def describe_size(size: int) -> str:
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} MB"
    return f"{max(1, size // 1024)} KB"
