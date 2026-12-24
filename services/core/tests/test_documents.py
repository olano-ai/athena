"""Document reading for briefs and client feedback (ADR-0054)."""

import io
from email.message import EmailMessage

import pytest
from docx import Document
from PIL import Image
from pptx import Presentation
from pptx.util import Inches
from pypdf import PdfWriter

from athena.ingest.documents import UnsupportedFile, read_document, sniff


def _pptx() -> bytes:
    prs = Presentation()
    for title in ("Chinese New Year hampers", "Pineapple tart hamper, $58"):
        s = prs.slides.add_slide(prs.slide_layouts[5])
        s.shapes.title.text = title  # type: ignore[union-attr]
        box = s.shapes.add_textbox(Inches(1), Inches(2), Inches(4), Inches(1))
        box.text_frame.text = "Order 3 days ahead"
    s.notes_slide.notes_text_frame.text = "Mention pickup dates"  # type: ignore[union-attr]
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def _docx() -> bytes:
    d = Document()
    d.add_heading("Objective", level=1)
    d.add_paragraph("Sell 300 hampers by 5 Feb.")
    d.add_heading("Audience", level=1)
    d.add_paragraph("Families in the east.")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _pdf() -> bytes:
    w = PdfWriter()
    w.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def _eml() -> bytes:
    m = EmailMessage()
    m["From"] = "Mei Ling <owner@example.com>"
    m["Subject"] = "CNY plans"
    m["Date"] = "Thu, 05 Nov 2026 10:00:00 +0800"
    m.set_content("Hi team! We want to push the pineapple tart hamper, $58.")
    m.add_alternative(
        "<p>Hi team! We want to push the <b>pineapple tart hamper</b>, $58.</p><script>alert(1)</script>",
        subtype="html",
    )
    m.add_attachment(b"%PDF-1.4", maintype="application", subtype="pdf", filename="brief.pdf")
    return bytes(m)


def test_powerpoint_slides_and_notes_are_read_with_slide_numbers() -> None:
    kind, segs = read_document(_pptx(), "deck.pptx")
    assert kind == "pptx" and [s.ref for s in segs] == ["PowerPoint slide 1", "PowerPoint slide 2"]
    assert "$58" in segs[1].text and "Speaker notes: Mention pickup dates" in segs[1].text


def test_word_sections_follow_headings() -> None:
    kind, segs = read_document(_docx(), "brief.docx")
    assert kind == "docx" and [s.ref for s in segs] == ["Word section 1", "Word section 2"]
    assert "300 hampers" in segs[0].text and "Families" in segs[1].text


def test_email_headers_body_and_attachment_names() -> None:
    kind, segs = read_document(_eml(), "fwd.eml")
    assert kind == "email" and segs[0].ref == "Email"
    assert "Subject: CNY plans" in segs[0].text and "pineapple tart hamper" in segs[0].text
    assert "alert(1)" not in segs[0].text
    assert "brief.pdf" in segs[1].text


def test_pdf_pages_are_numbered() -> None:
    kind, segs = read_document(_pdf(), "x.pdf")
    assert kind == "pdf" and segs == []  # a blank page has no text


def test_types_come_from_the_bytes_not_the_name() -> None:
    img = io.BytesIO()
    Image.new("RGB", (4, 4)).save(img, "PNG")
    assert sniff(img.getvalue(), "brief.pdf") == "image"
    assert sniff(_docx(), "photo.jpg") == "docx"
    with pytest.raises(UnsupportedFile):
        sniff(b"\x00\x01\x02\xff\xfe binary", "brief.txt")
    with pytest.raises(UnsupportedFile):
        read_document(b"%PDF-1.7 this is not really a pdf", "x.pdf")


def _avif() -> bytes:
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (40, 30), (200, 30, 30)).save(buf, "AVIF")
    return buf.getvalue()


def test_avif_photos_are_images_and_heic_is_explained() -> None:
    """AVIF and HEIC share MP4's container: read the brands, never take a photo for a video."""
    import pytest

    from athena.ingest.documents import UnsupportedFile, sniff

    assert sniff(_avif(), "gentle-monster-intelligence-photo10.avif") == "image"
    heic = b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic" + b"\x00" * 32
    with pytest.raises(UnsupportedFile, match="HEIC"):
        sniff(heic, "IMG_0001.HEIC")
    mp4 = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2" + b"\x00" * 32
    assert sniff(mp4, "clip.mp4") == "video"
