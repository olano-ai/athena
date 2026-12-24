"""Palette distance (ADR-0014 check 2) and composition safety (check 5), with no model call.

Dominant colours come from a median-cut quantisation of a small copy of the plate; each is compared
with the brand palette by CIEDE2000 in CIELAB. Near-neutral colours (white walls, shadows, grey
tables) are ignored: a photo cannot avoid them and the brand does not own them. The score is the
area-weighted mean of each dominant colour's distance to the nearest brand colour.
"""

from __future__ import annotations

import io
import math
from dataclasses import dataclass

from PIL import Image, ImageFilter, ImageStat

# --- colour maths -------------------------------------------------------------------------------


def hex_to_rgb(hex_: str) -> tuple[int, int, int]:
    h = hex_.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def rgb_to_lab(rgb: tuple[int, int, int]) -> tuple[float, float, float]:
    def lin(c: float) -> float:
        c /= 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (lin(c) for c in rgb)
    x = (0.4124564 * r + 0.3575761 * g + 0.1804375 * b) / 0.95047
    y = 0.2126729 * r + 0.7151522 * g + 0.0721750 * b
    z = (0.0193339 * r + 0.1191920 * g + 0.9503041 * b) / 1.08883

    def f(t: float) -> float:
        return t ** (1 / 3) if t > 216 / 24389 else (841 / 108) * t + 4 / 29

    fx, fy, fz = f(x), f(y), f(z)
    return 116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)


def delta_e_2000(lab1: tuple[float, float, float], lab2: tuple[float, float, float]) -> float:
    """CIEDE2000 (Sharma, Wu and Dalal 2005), kl = kc = kh = 1."""
    l1, a1, b1 = lab1
    l2, a2, b2 = lab2
    c1, c2 = math.hypot(a1, b1), math.hypot(a2, b2)
    c_bar = (c1 + c2) / 2
    g = 0.5 * (1 - math.sqrt(c_bar**7 / (c_bar**7 + 25**7)))
    a1p, a2p = (1 + g) * a1, (1 + g) * a2
    c1p, c2p = math.hypot(a1p, b1), math.hypot(a2p, b2)

    def hp(a: float, b: float) -> float:
        if a == 0 and b == 0:
            return 0.0
        h = math.degrees(math.atan2(b, a))
        return h + 360 if h < 0 else h

    h1p, h2p = hp(a1p, b1), hp(a2p, b2)
    dlp = l2 - l1
    dcp = c2p - c1p
    if c1p * c2p == 0:
        dhp = 0.0
    else:
        dh = h2p - h1p
        if dh > 180:
            dh -= 360
        elif dh < -180:
            dh += 360
        dhp = dh
    d_hp = 2 * math.sqrt(c1p * c2p) * math.sin(math.radians(dhp / 2))
    lp_bar = (l1 + l2) / 2
    cp_bar = (c1p + c2p) / 2
    if c1p * c2p == 0:
        hp_bar = h1p + h2p
    else:
        s = h1p + h2p
        if abs(h1p - h2p) <= 180:
            hp_bar = s / 2
        elif s < 360:
            hp_bar = (s + 360) / 2
        else:
            hp_bar = (s - 360) / 2
    t = (
        1
        - 0.17 * math.cos(math.radians(hp_bar - 30))
        + 0.24 * math.cos(math.radians(2 * hp_bar))
        + 0.32 * math.cos(math.radians(3 * hp_bar + 6))
        - 0.20 * math.cos(math.radians(4 * hp_bar - 63))
    )
    d_theta = 30 * math.exp(-(((hp_bar - 275) / 25) ** 2))
    rc = 2 * math.sqrt(cp_bar**7 / (cp_bar**7 + 25**7))
    sl = 1 + (0.015 * (lp_bar - 50) ** 2) / math.sqrt(20 + (lp_bar - 50) ** 2)
    sc = 1 + 0.045 * cp_bar
    sh = 1 + 0.015 * cp_bar * t
    rt = -math.sin(math.radians(2 * d_theta)) * rc
    return math.sqrt((dlp / sl) ** 2 + (dcp / sc) ** 2 + (d_hp / sh) ** 2 + rt * (dcp / sc) * (d_hp / sh))


# --- dominant colours -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Dominant:
    hex: str
    share: float  # 0..1 of the sampled pixels
    chroma: float


def dominant_colours(data: bytes, *, count: int = 8) -> list[Dominant]:
    with Image.open(io.BytesIO(data)) as im:
        small = im.convert("RGB")
        small.thumbnail((160, 160))
        q = small.quantize(colors=count, method=Image.Quantize.MEDIANCUT)
        palette: list[int] = list(q.getpalette() or [])
        raw: list[tuple[int, int]] = [
            (int(n), int(idx)) for n, idx in (q.getcolors() or []) if isinstance(idx, int)
        ]
        counts = sorted(raw, reverse=True)
    total = sum(n for n, _ in counts) or 1
    out: list[Dominant] = []
    for n, idx in counts:
        r, g, b = palette[idx * 3 : idx * 3 + 3]
        lab = rgb_to_lab((r, g, b))
        out.append(Dominant(f"#{r:02x}{g:02x}{b:02x}", n / total, math.hypot(lab[1], lab[2])))
    return out


NEUTRAL_CHROMA = 14.0  # below this a colour reads as white, grey, black or a faint tint


@dataclass(frozen=True)
class PaletteScore:
    delta_e: float | None  # area-weighted mean distance of coloured areas to the nearest brand colour
    coloured_share: float  # how much of the plate is not neutral
    nearest: list[tuple[str, str, float]]  # (plate colour, brand colour, distance), by area


def palette_distance(data: bytes, brand_hexes: list[str]) -> PaletteScore:
    labs = [(h, rgb_to_lab(hex_to_rgb(h))) for h in brand_hexes]
    if not labs:
        return PaletteScore(None, 0.0, [])
    coloured = [d for d in dominant_colours(data) if d.chroma >= NEUTRAL_CHROMA]
    share = sum(d.share for d in coloured)
    if share < 0.05:
        return PaletteScore(None, share, [])  # a neutral plate cannot be off palette
    nearest: list[tuple[str, str, float]] = []
    weighted = 0.0
    for d in coloured:
        lab = rgb_to_lab(hex_to_rgb(d.hex))
        brand, dist = min(((h, delta_e_2000(lab, bl)) for h, bl in labs), key=lambda x: x[1])
        nearest.append((d.hex, brand, round(dist, 1)))
        weighted += dist * d.share
    return PaletteScore(round(weighted / share, 1), round(share, 3), nearest)


# --- composition safety (edge density where text will go) ------------------------------------------

ZONES: dict[str, tuple[float, float, float, float]] = {
    # fractions of width and height: left, top, right, bottom
    "the lower third of the frame": (0.0, 0.67, 1.0, 1.0),
    "the upper third of the frame": (0.0, 0.0, 1.0, 0.33),
    "the lower left quarter of the frame": (0.0, 0.5, 0.5, 1.0),
    "the lower right quarter of the frame": (0.5, 0.5, 1.0, 1.0),
    "the left half of the frame": (0.0, 0.0, 0.5, 1.0),
    "the right half of the frame": (0.5, 0.0, 1.0, 1.0),
}


@dataclass(frozen=True)
class ZoneClutter:
    zone: str
    zone_edges: float
    whole_edges: float

    @property
    def ratio(self) -> float:
        return self.zone_edges / self.whole_edges if self.whole_edges else 0.0


def zone_clutter(data: bytes, zone: str) -> ZoneClutter | None:
    box = ZONES.get(zone)
    if box is None:
        return None
    with Image.open(io.BytesIO(data)) as im:
        grey = im.convert("L")
        grey.thumbnail((256, 256))
        edges = grey.filter(ImageFilter.FIND_EDGES)
        w, h = edges.size
        region = edges.crop((round(box[0] * w), round(box[1] * h), round(box[2] * w), round(box[3] * h)))
        return ZoneClutter(zone, ImageStat.Stat(region).mean[0], ImageStat.Stat(edges).mean[0])
