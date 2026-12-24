"""The layout compositor (ADR-0013, ADR-0040): a plate plus text and logo, rendered by headless Chromium.

Templates come from ``layouts/base/<family>/``. The compositor binds the BrandKit to template
tokens, chooses text colours that pass WCAG contrast on each slot's background (a brand colour where
the family asks for one and it passes, else the surface's own text colour), tells the page whether
the logo and each brand surface are dark or light so the logo gets a backing only when it needs one,
shrinks text to fit, and reports any slot that still does not fit. Renders run one at a time
(ADR-0052: one small container). The page has no network access except Google Fonts.
"""

from __future__ import annotations

import base64
import contextlib
import html
import os
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from string import Template
from typing import Any

import yaml

from athena.config import find_upwards
from athena.locales import locale
from athena.schemas.production import SIZES, BrandTokens, TextLayers

SLOTS = ("headline", "subline", "cta", "badge", "legal")
_render_lock = threading.Lock()
_shared = threading.local()  # a Chromium kept open by reuse_browser(), for this thread only


@contextlib.contextmanager
def reuse_browser() -> Iterator[None]:
    """Inside this block, renders on this thread share one Chromium instead of launching one each.

    Opt-in: outside it, every render launches and closes its own browser as before. Playwright's
    sync objects belong to the thread that made them, so the browser is never shared across threads."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get("ATHENA_CHROMIUM_PATH") or None)
        _shared.browser = browser
        try:
            yield
        finally:
            _shared.browser = None
            browser.close()


# --- colour and contrast (WCAG 2.2) -----------------------------------------------------------


def _channel(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def luminance(hex_: str) -> float:
    h = hex_.lstrip("#")
    r, g, b = (_channel(int(h[i : i + 2], 16) / 255) for i in (0, 2, 4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def blend(top: str, alpha: float, bottom: str) -> str:
    t = [int(top.lstrip("#")[i : i + 2], 16) for i in (0, 2, 4)]
    u = [int(bottom.lstrip("#")[i : i + 2], 16) for i in (0, 2, 4)]
    return "#" + "".join(f"{round(alpha * x + (1 - alpha) * y):02x}" for x, y in zip(t, u, strict=True))


def best_on(bg: str, *, preferred: tuple[str, ...] = ()) -> str:
    """A text colour for this background: a brand colour if it passes 4.5:1, else white or near-black."""
    for c in preferred:
        if contrast(c, bg) >= 4.5:
            return c
    return "#ffffff" if contrast("#ffffff", bg) >= contrast("#111111", bg) else "#111111"


def is_dark(hex_: str) -> bool:
    return contrast("#ffffff", hex_) >= contrast("#111111", hex_)


def logo_tone(data: bytes) -> str:
    """``dark`` or ``light``: the average luminance of the logo's opaque pixels. Decides whether the logo
    needs a backing where a family places it (``_shared.css``)."""
    import io

    from PIL import Image, ImageStat

    try:
        img = Image.open(io.BytesIO(data)).convert("RGBA")
    except Exception:  # an SVG or an odd file: assume the common case, a dark logo
        return "dark"
    img.thumbnail((96, 96))
    opaque = img.getchannel("A").point([0] * 96 + [255] * 160)  # pixels with alpha >= 96
    if not opaque.getbbox():
        return "dark"
    mean = ImageStat.Stat(img.convert("L"), mask=opaque).mean[0]
    return "dark" if mean / 255 < 0.55 else "light"


# --- families ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Family:
    name: str
    version: str
    label: str
    description: str
    ratios: tuple[str, ...]
    slots: dict[str, dict[str, Any]]
    scrim: dict[str, Any] | None
    template: str
    # For generated plates (ADR-0012, ADR-0013): the area the model keeps plain for composited text,
    # and how much of the plate the template shows.
    keep_clear: str = ""
    plate_hint: str = ""


def layouts_dir() -> Path:
    return Path(os.environ.get("ATHENA_LAYOUTS_DIR") or find_upwards("layouts/base"))


@lru_cache
def families() -> dict[str, Family]:
    out: dict[str, Family] = {}
    for folder in sorted(p for p in layouts_dir().iterdir() if p.is_dir()):
        meta = yaml.safe_load((folder / "family.yaml").read_text(encoding="utf-8"))
        out[meta["name"]] = Family(
            name=meta["name"],
            version=str(meta["version"]),
            label=meta.get("label", meta["name"]),
            description=meta.get("description", ""),
            ratios=tuple(meta["ratios"]),
            slots=meta.get("slots", {}),
            scrim=meta.get("scrim"),
            template=(folder / "template.html").read_text(encoding="utf-8"),
            keep_clear=str(meta.get("keep_clear") or ""),
            plate_hint=str(meta.get("plate_hint") or ""),
        )
    return out


def shared_css() -> str:
    return (layouts_dir() / "_shared.css").read_text(encoding="utf-8")


# --- binding ----------------------------------------------------------------------------------


@dataclass
class Bound:
    html: str
    colours: dict[str, str]
    contrast_pairs: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    script_fonts: list[str] = field(default_factory=list[str])  # ADR-0041: loaded before measuring
    text: str = ""


def _tokens(brand: BrandTokens) -> dict[str, str]:
    palette = (brand.primary, brand.secondary, brand.accent, brand.text, brand.background)
    on = {
        "primary": best_on(brand.primary, preferred=(brand.background,)),
        "secondary": best_on(brand.secondary, preferred=(brand.text, brand.background)),
        "accent": best_on(brand.accent, preferred=(brand.text,)),
        "background": best_on(brand.background, preferred=(brand.text, brand.primary)),
    }
    del palette
    return {
        "primary": brand.primary,
        "secondary": brand.secondary,
        "accent": brand.accent,
        "background": brand.background,
        "text": brand.text,
        **{f"on-{k}": v for k, v in on.items()},
    }


def bind(
    family: Family,
    ratio: str,
    text: TextLayers,
    brand: BrandTokens,
    plate_data_uri: str,
    logo_data_uri: str | None,
    language: str = "en",
    extra_css: str = "",
    logo_tone_: str | None = None,
) -> Bound:
    tokens = _tokens(brand)
    css_vars = "".join(f"--{k}:{v};" for k, v in tokens.items())
    # What each slot's text sits on, for the contrast check in QA, and the colour the template paints it.
    # A slot may ask for a brand colour (``fg: primary``); it gets it only where it passes, else the surface's
    # own text colour. A translucent panel (``alpha``) is checked over the worst photo behind it.
    pairs: list[dict[str, Any]] = []
    for slot, spec in family.slots.items():
        if slot == "logo":
            continue
        large = bool(spec.get("large"))
        need = 3.0 if large else 4.5
        on = str(spec.get("bg", "background"))
        if on == "scrim" and family.scrim:
            # Worst case: the fade over a white part of the photo.
            bg = blend(family.scrim["colour"], float(family.scrim["alpha"]), "#ffffff")
            fg = "#ffffff"
        else:
            solid = tokens.get(on, brand.background)
            fg = tokens.get(f"on-{on}", best_on(solid))
            bg = solid
            if spec.get("alpha") is not None:
                a = float(spec["alpha"])
                # The photo behind the panel pulls it towards white or black: take the worse one.
                bg = min(
                    (blend(solid, a, "#ffffff"), blend(solid, a, "#000000")), key=lambda c: contrast(fg, c)
                )
            want = tokens.get(str(spec.get("fg", "")), "")
            if want and contrast(want, bg) >= need:
                fg = want
        css_vars += f"--fg-{slot}:{fg};"
        if (getattr(text, slot, None) or "").strip():
            pairs.append(
                {"slot": slot, "fg": fg, "bg": bg, "large": large, "ratio": round(contrast(fg, bg), 2)}
            )
    # Script-aware fonts (ADR-0041): the brand font first, then a paired font for the script it lacks.
    loc = locale(language)
    extra = "".join(f",'{f}'" for f in loc.fonts)
    css_vars += f"--font-heading:'{brand.heading_font}'{extra};--font-body:'{brand.body_font}'{extra};"
    values: dict[str, str] = {"plate": plate_data_uri}
    for slot in SLOTS:
        value = getattr(text, slot) or ""
        values[slot] = html.escape(value)
        values[f"{slot}_class"] = "" if value.strip() else "empty"
    values["logo"] = (
        f'<span class="logo-chip" data-slot="logo"><img alt="" src="{logo_data_uri}"></span>'
        if logo_data_uri
        else ""
    )
    body = Template(family.template).safe_substitute(values)
    fonts = sorted({f for f in [*brand.google_fonts, *loc.fonts] if f})
    font_link = (
        '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?'
        + "&".join(f"family={html.escape(f).replace(' ', '+')}:wght@400;700;800" for f in fonts)
        + '&display=block">'
        if fonts
        else ""
    )
    w, h = SIZES[ratio]
    classes = [f"r-{ratio.replace(':', 'x')}", f"logo-{logo_tone_ or 'dark'}"]
    for k in ("primary", "secondary", "background"):
        classes.append(f"{k}-{'dark' if is_dark(tokens[k]) else 'light'}")
    doc = (
        f'<!doctype html><html lang="{loc.tag}"><head><meta charset="utf-8">{font_link}'
        f"<style>:root{{{css_vars}}} html,body{{width:{w}px;height:{h}px}}{shared_css()}</style></head>"
        f'<body class="{" ".join(classes)}">{body}'
        # The client's kit adjustments (ADR-0040) come last, so they win over the family's styles.
        + (f"<style>{extra_css}</style>" if extra_css else "")
        + "</body></html>"
    )
    placed = " ".join(str(getattr(text, s) or "") for s in SLOTS)
    return Bound(doc, tokens, pairs, list(loc.fonts), placed)


FIT_JS = """
() => {
  // Tight line heights let descenders overhang the line box a little; that is not overflow.
  const slack = (el) => Math.max(2, parseFloat(getComputedStyle(el).fontSize) * 0.15);
  const over = (el) => el.scrollHeight > el.clientHeight + slack(el) || el.scrollWidth > el.clientWidth + 1;
  const slots = [...document.querySelectorAll('[data-slot][data-fit]')]
    .filter((el) => !el.classList.contains('empty'));
  const boxes = [...document.querySelectorAll('[data-fit-box]')];
  for (const el of slots) { el.style.fontSize = Number(el.dataset.max || 48) + 'px'; }
  // Shrink until every slot and box fits, keeping the hierarchy: the slot that still has the most of its own
  // range left gives way first, so the headline and the subline come down together instead of the headline
  // collapsing to its minimum while the subline stays large. A slot that itself overflows goes first.
  const order = ['headline', 'subline', 'cta', 'badge'];
  const room = (s) => {
    const max = Number(s.dataset.max || 48), min = Number(s.dataset.min || 16);
    return max > min ? (parseFloat(s.style.fontSize) - min) / (max - min) : 0;
  };
  for (let i = 0; i < 400; i++) {
    const tight = slots.some(over) || boxes.some(over);
    if (!tight) break;
    const can = order.map((n) => slots.find((s) => s.dataset.slot === n))
      .filter((s) => s && parseFloat(s.style.fontSize) > Number(s.dataset.min || 16));
    if (!can.length) break;
    const own = can.filter(over);
    const pool = own.length ? own : can;
    const el = pool.reduce((a, b) => (room(b) > room(a) + 0.08 ? b : a));
    el.style.fontSize = (parseFloat(el.style.fontSize) - 2) + 'px';
  }
  const failed = slots.filter(over).map((el) => el.dataset.slot);
  if (boxes.some(over)) failed.push('layout');
  const sizes = Object.fromEntries(slots.map((el) => [el.dataset.slot, parseFloat(el.style.fontSize)]));
  return { failed, sizes };
}
"""


@dataclass(frozen=True)
class Rendered:
    png: bytes
    width: int
    height: int
    overflow: list[str]
    sizes: dict[str, int]
    colours: dict[str, str]
    contrast_pairs: list[dict[str, Any]]


def data_uri(data: bytes, mime: str) -> str:
    return f"data:{mime};base64,{base64.b64encode(data).decode()}"


def _shoot(browser: Any, bound: Any, w: int, h: int) -> tuple[bytes, dict[str, Any]]:
    """One picture in a fresh context sized to it: load the bound template, wait for fonts,
    measure, screenshot, then close the context. (Resizing one shared page between pictures made
    headless Chromium fail screenshots now and then, so each picture gets its own context.)"""
    context = browser.new_context(viewport={"width": w, "height": h}, device_scale_factor=1)
    try:
        page = context.new_page()
        # Only data URIs and Google Fonts load; anything else a template or plate refers to is refused.
        page.route(
            "**/*",
            lambda route: (
                route.continue_()
                if route.request.url.startswith(
                    ("https://fonts.googleapis.com/", "https://fonts.gstatic.com/")
                )
                else route.abort()
            ),
        )
        page.set_content(bound.html, wait_until="load", timeout=20_000)
        # A web font that does not load falls back to the system font.
        with contextlib.suppress(Exception):
            page.wait_for_function("document.fonts.status === 'loaded'", timeout=8_000)
        # Script fonts load lazily, per glyph range: ask for the text's glyphs before measuring.
        if bound.script_fonts:
            with contextlib.suppress(Exception):
                page.evaluate(
                    "([fonts, text]) => Promise.race([Promise.all(fonts.flatMap((f) => "
                    "['400', '700', '800'].map((w) => "
                    'document.fonts.load(`${w} 48px "${f}"`, text)))), '
                    "new Promise((r) => setTimeout(r, 8000))])",
                    [bound.script_fonts, bound.text],
                )
        fit: dict[str, Any] = page.evaluate(FIT_JS)
        return _capture(page, w, h), fit
    finally:
        context.close()


_FRAMES = "() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))"


def _capture(page: Any, w: int, h: int) -> bytes:
    """Headless Chromium now and then answers "Unable to capture screenshot" when it has not painted
    a frame yet. Waiting for two animation frames and asking again recovers it; a second failure is
    raised so ``_shoot_retrying`` can try once more in a fresh context."""
    from playwright.sync_api import Error as PlaywrightError

    try:
        return page.screenshot(type="png", clip={"x": 0, "y": 0, "width": w, "height": h})
    except PlaywrightError as exc:
        if "capture screenshot" not in str(exc):
            raise
    with contextlib.suppress(Exception):
        page.evaluate(_FRAMES)
    return page.screenshot(type="png", clip={"x": 0, "y": 0, "width": w, "height": h})


def _shoot_retrying(browser: Any, bound: Any, w: int, h: int) -> tuple[bytes, dict[str, Any]]:
    from playwright.sync_api import Error as PlaywrightError

    try:
        return _shoot(browser, bound, w, h)
    except PlaywrightError as exc:
        if "capture screenshot" not in str(exc):
            raise
        return _shoot(browser, bound, w, h)  # once more in a fresh context; a third failure is real


def render(
    family: Family,
    ratio: str,
    text: TextLayers,
    brand: BrandTokens,
    plate: tuple[bytes, str],
    logo: tuple[bytes, str] | None = None,
    language: str = "en",
    extra_css: str = "",
) -> Rendered:
    from playwright.sync_api import sync_playwright

    bound = bind(
        family,
        ratio,
        text,
        brand,
        data_uri(*plate),
        data_uri(*logo) if logo else None,
        language,
        extra_css,
        logo_tone(logo[0]) if logo else None,
    )
    w, h = SIZES[ratio]
    shared = getattr(_shared, "browser", None)
    if shared is not None and shared.is_connected():
        with _render_lock:
            png, fit = _shoot_retrying(shared, bound, w, h)
    else:
        with _render_lock, sync_playwright() as p:
            browser = p.chromium.launch(executable_path=os.environ.get("ATHENA_CHROMIUM_PATH") or None)
            try:
                png, fit = _shoot_retrying(browser, bound, w, h)
            finally:
                browser.close()
    return Rendered(
        png=png,
        width=w,
        height=h,
        overflow=list(fit.get("failed", [])),
        sizes={k: int(v) for k, v in (fit.get("sizes") or {}).items()},
        colours=bound.colours,
        contrast_pairs=bound.contrast_pairs,
    )
