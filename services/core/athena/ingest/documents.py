"""Read uploaded files into text with where each part came from (ADR-0054, ADR-0023).

Files from clients are untrusted. We detect the real type from the bytes (never the file name or
the browser's claim), cap sizes, pages and text length, and return plain text segments, each
with a reference such as "PDF p.2" or "PowerPoint slide 4", so extraction steps can quote their
sources. The text goes into prompts only as quoted data.

In the lean development layout this runs in the backend process with these limits; the
production layout moves it to the sandboxed media worker (ADR-0051).
"""

from __future__ import annotations

import email
import email.policy
import io
import re
import zipfile
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Literal

Kind = Literal["pdf", "pptx", "docx", "email", "text", "image", "video"]
MAX_PAGES = 300
MAX_CHARS = 400_000

MIME: dict[Kind, str] = {
    "pdf": "application/pdf",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "email": "message/rfc822",
    "text": "text/plain",
    "image": "image/*",
    "video": "video/*",
}


class UnsupportedFile(ValueError):
    pass


@dataclass(frozen=True)
class Segment:
    ref: str
    text: str


def sniff(data: bytes, filename: str = "") -> Kind:
    """The file's real type, from its bytes."""
    head = data[:16]
    if head.startswith(b"%PDF-"):
        return "pdf"
    if head.startswith(b"PK\x03\x04"):
        try:
            names = set(zipfile.ZipFile(io.BytesIO(data)).namelist())
        except zipfile.BadZipFile as exc:
            raise UnsupportedFile("a damaged zip file") from exc
        if "ppt/presentation.xml" in names:
            return "pptx"
        if "word/document.xml" in names:
            return "docx"
        raise UnsupportedFile("a zip file that is not PowerPoint or Word")
    if head.startswith((b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n", b"GIF8")) or (
        head[:4] == b"RIFF" and data[8:12] == b"WEBP"
    ):
        return "image"
    if data[4:8] == b"ftyp":
        # ISO media files share one container: AVIF and HEIC photos look like MP4 videos until
        # their brands are read (the major brand, then the compatible brands in the ftyp box).
        size = int.from_bytes(data[0:4], "big")
        brands = {data[i : i + 4] for i in range(8, max(12, min(size, 64)), 4)}
        if brands & {b"avif", b"avis"}:
            return "image"  # re-encoded to PNG on upload; image models do not take AVIF
        if brands & {b"heic", b"heix", b"heim", b"heis", b"hevc", b"hevx", b"mif1", b"msf1"}:
            raise UnsupportedFile(
                "an iPhone HEIC photo, which Athena cannot read yet. Export it as JPEG first "
                "(on the iPhone: Settings, Camera, Formats, Most Compatible)"
            )
        return "video"
    if head.startswith(b"\x1aE\xdf\xa3"):
        return "video"
    try:
        text = data[:4000].decode("utf-8")
    except UnicodeDecodeError as exc:
        raise UnsupportedFile("a file type Athena does not read") from exc
    if re.search(r"(?mi)^(from|subject|date|to|received|message-id):", text[:2000]) and (
        filename.lower().endswith(".eml") or re.search(r"(?mi)^subject:", text)
    ):
        return "email"
    return "text"


def _cap(segments: list[Segment]) -> list[Segment]:
    out: list[Segment] = []
    total = 0
    for s in segments:
        text = re.sub(r"[ \t]+", " ", s.text).strip()
        if not text:
            continue
        if total + len(text) > MAX_CHARS:
            out.append(Segment(s.ref, text[: MAX_CHARS - total] + " [truncated]"))
            break
        out.append(Segment(s.ref, text))
        total += len(text)
    return out


def _pdf(data: bytes) -> list[Segment]:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        raise UnsupportedFile("a password-protected PDF")
    pages = reader.pages[:MAX_PAGES]
    return [Segment(f"PDF p.{i + 1}", page.extract_text() or "") for i, page in enumerate(pages)]


def _pptx(data: bytes) -> list[Segment]:
    from pptx import Presentation

    prs = Presentation(io.BytesIO(data))
    out: list[Segment] = []
    for i, slide in enumerate(list(prs.slides)[:MAX_PAGES]):
        parts: list[str] = []
        for shape in slide.shapes:
            if getattr(shape, "has_text_frame", False) and shape.text_frame.text:  # type: ignore[attr-defined]
                parts.append(shape.text_frame.text)  # type: ignore[attr-defined]
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
            notes = slide.notes_slide.notes_text_frame.text
            if notes:
                parts.append(f"Speaker notes: {notes}")
        out.append(Segment(f"PowerPoint slide {i + 1}", "\n".join(parts)))
    return out


def _docx(data: bytes) -> list[Segment]:
    from docx import Document

    doc = Document(io.BytesIO(data))
    out: list[Segment] = []
    section, buf = 1, []
    for para in doc.paragraphs:
        if para.style is not None and str(para.style.name).startswith("Heading") and buf:
            out.append(Segment(f"Word section {section}", "\n".join(buf)))
            section, buf = section + 1, []
        if para.text.strip():
            buf.append(para.text)
    for table in doc.tables:
        for row in table.rows:
            buf.append(" | ".join(c.text for c in row.cells))
    if buf:
        out.append(Segment(f"Word section {section}", "\n".join(buf)))
    return out


class _Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("script", "style"):
            self.skip += 1
        if tag in ("br", "p", "div", "li", "tr"):
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style"):
            self.skip -= 1

    def handle_data(self, data: str) -> None:
        if not self.skip:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    p = _Text()
    p.feed(html)
    return re.sub(r"\n\s*\n+", "\n\n", "".join(p.parts)).strip()


def _email(data: bytes) -> list[Segment]:
    msg = email.message_from_bytes(data, policy=email.policy.default)
    head = "\n".join(f"{k}: {msg[k]}" for k in ("From", "To", "Date", "Subject") if msg[k])
    body_part = msg.get_body(preferencelist=("plain", "html"))  # type: ignore[attr-defined]
    body = ""
    if body_part is not None:
        content = body_part.get_content()
        body = html_to_text(content) if body_part.get_content_type() == "text/html" else content
    attachments = [p.get_filename() for p in msg.iter_attachments() if p.get_filename()]  # type: ignore[attr-defined]
    out = [Segment("Email", f"{head}\n\n{body}")]
    if attachments:
        out.append(
            Segment("Email attachments", "Attached to the email: " + ", ".join(a for a in attachments if a))
        )
    return out


def read_document(data: bytes, filename: str = "") -> tuple[Kind, list[Segment]]:
    """The file's type and its text segments. Images and video have no text (the media library takes them)."""
    kind = sniff(data, filename)
    try:
        if kind == "pdf":
            segs = _pdf(data)
        elif kind == "pptx":
            segs = _pptx(data)
        elif kind == "docx":
            segs = _docx(data)
        elif kind == "email":
            segs = _email(data)
        elif kind == "text":
            segs = [Segment("Text", data.decode("utf-8", errors="replace"))]
        else:
            segs = []
    except UnsupportedFile:
        raise
    except Exception as exc:  # a malformed document must not take the request down
        raise UnsupportedFile(f"a {kind} file Athena could not read") from exc
    return kind, _cap(segs)
