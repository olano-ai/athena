"""Picture similarity by perceptual fingerprint (ADR-0060): is a picture close to a competitor's?

A 64-bit difference hash (dHash): the picture shrunk to 9 x 8 in grey, one bit per neighbouring
pair (is the left pixel brighter?). Close pictures differ in few bits, whatever their size or file
format. It catches near copies and close re-shoots of the same composition, not shared ideas.
Similarity is shown at the gates with a link, never a block (ADR-0060).
"""

from __future__ import annotations

import io

CLOSE_BITS = 10  # of 64: at or below this, the pictures are shown as close


def dhash(data: bytes) -> str | None:
    """The picture's fingerprint as 16 hex characters, or None when it cannot be read."""
    try:
        from PIL import Image

        with Image.open(io.BytesIO(data)) as im:
            small = im.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
            px = list(small.tobytes())  # one byte per pixel in grey ("L")
    except Exception:  # noqa: BLE001 - a picture we cannot read is simply not compared
        return None
    bits = 0
    for row in range(8):
        for col in range(8):
            bits = (bits << 1) | (1 if px[row * 9 + col] > px[row * 9 + col + 1] else 0)
    return f"{bits:016x}"


def distance(a: str, b: str) -> int:
    """How many of the 64 bits differ (0: the same picture)."""
    return bin(int(a, 16) ^ int(b, 16)).count("1")


def similarity(a: str, b: str) -> float:
    return round(1 - distance(a, b) / 64, 2)
