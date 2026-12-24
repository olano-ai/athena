"""Building a client's brand library (ADR-0009, ADR-0030, ADR-0052).

Three steps on the run engine (machine ``brand_library``):

- ``ingest.crawl``: Firecrawl maps the site and scrapes up to 12 chosen pages with measured
  branding; without a Firecrawl key (or if it fails at the start) a basic crawler fetches the pages
  itself through the SSRF-safe fetcher and reads colours and fonts from the CSS. → CrawlSnapshot
- ``brand.measure`` (no LLM): colour, font and logo candidates, the copy corpus as numbered
  snippets (plus brand files staff uploaded), products, contact facts. → BrandMeasurements
- ``brand.interpret`` (T2): one typed call that may only choose candidates by id and quote
  snippets verbatim; the result is checked and split into BrandKit, CompanyProfile and OfferingKits.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Iterable
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import select

from athena.artifacts import NewArtifact
from athena.db.tables import Upload, Workspace
from athena.ingest.site import css_colours, css_fonts, norm_hex, parse_page, same_site, select_pages
from athena.llm import call_structured, quote_untrusted, step_meter
from athena.llm.gateway import Meter
from athena.llm.routing import Routing
from athena.orchestration.steps import StepContext, StepOutput, Tally, step
from athena.prompts.registry import get_prompt
from athena.schemas.brand import (
    BrandColour,
    BrandFont,
    BrandInterpretation,
    BrandKit,
    BrandLogo,
    BrandMeasurements,
    ColourCandidate,
    ColourChange,
    ColourRole,
    CompanyProfile,
    CrawledPage,
    CrawlSnapshot,
    Example,
    FontCandidate,
    FontChange,
    LibraryDiff,
    LogoCandidate,
    LogoColour,
    MeasuredProduct,
    OfferingChange,
    OfferingKit,
    Snippet,
)
from athena.secrets import providers as creds
from athena.tools.fetch import FetchBlocked, FetchFailed, SafeFetcher
from athena.tools.firecrawl import FirecrawlClient, FirecrawlError, usd_per_credit

MAX_PAGES = 12
BASIC_MAX_PAGES = 8
MAX_SNIPPETS = 300
THIN_SITE_WORDS = 300  # ADR-0009: below this, tone of voice is low confidence

# Seams for tests: the network clients the steps use.
firecrawl_client: Callable[[], FirecrawlClient] = FirecrawlClient
fetcher: Callable[[], SafeFetcher] = SafeFetcher


class CrawlFailed(Exception):
    pass


# --- crawl -----------------------------------------------------------------------------------


def _home(site: str) -> str:
    site = site.strip()
    if not re.match(r"^https?://", site):
        site = "https://" + site
    parts = urlsplit(site)
    return f"{parts.scheme}://{parts.netloc}/"


def _has_firecrawl_key() -> bool:
    from athena.db.engine import get_sessionmaker

    with get_sessionmaker()() as session:
        return creds.resolve(session, "firecrawl") is not None


def crawl_with_firecrawl(
    site: str,
    client: FirecrawlClient,
    meter: Callable[[str, int], None],
    *,
    max_pages: int = MAX_PAGES,
    formats: list[Any] | None = None,
) -> CrawlSnapshot:
    home = _home(site)
    urls, credits = client.map(home)
    meter("map", credits)
    pages: list[CrawledPage] = []
    skipped: list[str] = []
    for url in select_pages(home, urls, max_pages=max_pages):
        try:
            s = client.scrape(url, formats=formats)
        except FirecrawlError as exc:
            if not pages and exc.status in (401, 402, 403):
                raise  # the key or the account is the problem, not the page
            skipped.append(f"{url}: {exc}")
            continue
        meter(f"scrape:{url}", s.credits)
        meta = s.metadata
        pages.append(
            CrawledPage(
                url=s.url,
                title=str(meta.get("title") or ""),
                description=str(meta.get("description") or ""),
                markdown=s.markdown[:30_000],
                og_image=str(meta["ogImage"]) if meta.get("ogImage") else None,
                branding=s.branding,
                product=s.product,
                links=s.links[:300],
            )
        )
    if not pages:
        raise CrawlFailed("Firecrawl could not read any page of the site. " + "; ".join(skipped[:3]))
    return CrawlSnapshot(site=home, crawler="firecrawl", pages=pages, skipped=skipped)


def crawl_basic(site: str, f: SafeFetcher) -> CrawlSnapshot:
    """Fetch pages ourselves (SSRF-safe, no JavaScript), reading CSS for colours and fonts."""
    home = _home(site)
    try:
        first = f.get(home)
    except (FetchBlocked, FetchFailed) as exc:
        raise CrawlFailed(f"The website could not be fetched: {exc}") from exc
    if first.status >= 400:
        raise CrawlFailed(f"The website answered {first.status}.")
    home = first.final_url
    info = parse_page(home, first.text)
    pages = [_basic_page(info, f, stylesheets=3)]
    skipped: list[str] = []
    for url in select_pages(home, info.links, max_pages=BASIC_MAX_PAGES)[1:]:
        try:
            r = f.get(url)
        except (FetchBlocked, FetchFailed) as exc:
            skipped.append(f"{url}: {exc}")
            continue
        if r.status >= 400 or "html" not in r.content_type:
            skipped.append(f"{url}: answered {r.status}")
            continue
        pages.append(_basic_page(parse_page(r.final_url, r.text), f, stylesheets=0))
    return CrawlSnapshot(site=home, crawler="basic", pages=pages, skipped=skipped)


def _basic_page(info: Any, f: SafeFetcher, *, stylesheets: int) -> CrawledPage:
    css = info.css
    for href in info.stylesheets[:stylesheets]:
        if "fonts.googleapis.com" in href or not same_site(href, info.url):
            continue
        try:
            r = f.get(href)
            if r.status < 400:
                css += "\n" + r.text[:400_000]
        except (FetchBlocked, FetchFailed):
            continue
    branding: dict[str, object] = {
        "basic": {
            "theme_color": info.theme_color,
            "css_colours": dict(css_colours(css).most_common(24)),
            "css_fonts": dict(css_fonts(css).most_common(8)),
            "google_fonts": info.google_fonts,
            "logo_imgs": info.logo_imgs[:5],
            "icons": info.icons[:5],
        }
    }
    text = "\n\n".join(info.text_blocks)
    return CrawledPage(
        url=info.url,
        title=info.title[:300],
        description=info.description,
        markdown=text[:30_000],
        og_image=info.og_image,
        branding=branding,
        jsonld=info.jsonld[:20],
        links=info.links[:300],
    )


# --- measure (no LLM) ------------------------------------------------------------------------

ROLE_WEIGHT = {
    "primary": 6.0,
    "secondary": 3.5,
    "accent": 3.5,
    "link": 2.0,
    "background": 1.0,
    "textPrimary": 1.0,
}


def _rgb(h: str) -> tuple[int, int, int]:
    return int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)


def _close(a: str, b: str) -> bool:
    """Near-identical colours (a cheap stand-in for CIEDE2000 < 5 on sRGB values)."""
    return sum((x - y) ** 2 for x, y in zip(_rgb(a), _rgb(b), strict=True)) < 14**2


LOGO_SKIP_SHARE = 0.04  # colours under 4% of a logo are anti-aliasing or a detail, not the brand


def logo_colours(content: bytes, mime: str) -> list[LogoColour]:
    """The main colours of a logo file: fills in an SVG, or opaque pixels in a picture, by share.

    A picture's background (its four corners, when they agree) is left out, so a logo on a white
    or cream square reads as its marks, not as the square.
    """
    counts: dict[str, float] = {}

    def bump(h: str, n: float) -> None:
        key = next((k for k in counts if _close(k, h)), h)
        counts[key] = counts.get(key, 0.0) + n

    if "svg" in mime:
        text = content[:500_000].decode("utf-8", errors="replace")
        for m in re.finditer(
            r"(?:fill|stroke|stop-color)\s*[:=]\s*[\"']?\s*(#[0-9a-fA-F]{6}|#[0-9a-fA-F]{3})\b", text
        ):
            bump(norm_hex(m.group(1)), 1.0)
    else:
        import io

        from PIL import Image, UnidentifiedImageError

        try:
            img = Image.open(io.BytesIO(content))
            img.thumbnail((96, 96), Image.Resampling.NEAREST)  # no blended in-between colours
            rgba = img.convert("RGBA")
        except (UnidentifiedImageError, OSError, ValueError):
            return []
        w, h = rgba.size
        px = rgba.load()
        assert px is not None
        corners = [px[0, 0], px[w - 1, 0], px[0, h - 1], px[w - 1, h - 1]]
        bg: str | None = None
        if all(int(c[3]) >= 200 for c in corners):  # type: ignore[index]
            hexes = [f"#{int(c[0]):02x}{int(c[1]):02x}{int(c[2]):02x}" for c in corners]  # type: ignore[index]
            if all(_close(hexes[0], x) for x in hexes[1:]):
                bg = hexes[0]
        for y in range(h):
            for x in range(w):
                r, g, b, a = px[x, y]  # type: ignore[misc]
                if int(a) < 128:
                    continue
                hx = f"#{int(r):02x}{int(g):02x}{int(b):02x}"
                if bg is not None and _close(bg, hx):
                    continue
                bump(hx, 1.0)
    total = sum(counts.values())
    if not total:
        return []
    ranked = sorted(counts.items(), key=lambda kv: -kv[1])
    return [
        LogoColour(hex=hx, share=round(n / total, 3)) for hx, n in ranked if n / total >= LOGO_SKIP_SHARE
    ][:6]


def add_logo_colours(snapshot: CrawlSnapshot, f: SafeFetcher) -> CrawlSnapshot:
    """Read the likeliest logo's colours (the strongest evidence of a brand's own colours).

    Best effort: a logo that cannot be fetched or read leaves the snapshot as it was.
    """
    picks = [c for c in _logo_candidates(snapshot) if any("logo" in e for e in c.evidence)]
    for cand in picks[:2]:
        try:
            r = f.get(cand.url)
        except (FetchBlocked, FetchFailed):
            continue
        mime = r.content_type.split(";")[0].strip().lower()
        if r.status >= 400 or mime not in LOGO_MIMES or not r.content:
            continue
        found = logo_colours(r.content, mime)
        if found:
            return snapshot.model_copy(update={"logo_url": cand.url, "logo_colours": found})
    return snapshot


def _colour_candidates(snapshot: CrawlSnapshot) -> list[ColourCandidate]:
    weights: dict[str, float] = {}
    evidence: dict[str, list[str]] = {}

    def add(value: object, w: float, why: str) -> None:
        if not isinstance(value, str) or not re.fullmatch(
            r"#?[0-9a-fA-F]{6}|#?[0-9a-fA-F]{3}", value.strip()
        ):
            return
        h = norm_hex(value.strip())
        key = next((k for k in weights if _close(k, h)), h)
        weights[key] = weights.get(key, 0.0) + w
        if why not in evidence.setdefault(key, []) and len(evidence[key]) < 4:
            evidence[key].append(why)

    for lc in snapshot.logo_colours:  # first, so "in the logo" is never crowded out of the evidence
        r, g, b = _rgb(lc.hex)
        lettering = max(r, g, b) < 60 or min(r, g, b) > 235  # black or white type says little
        if lettering:
            add(lc.hex, 1.0, f"black or white lettering in the logo ({round(lc.share * 100)}% of it)")
        else:
            add(lc.hex, 2.0 + 8.0 * lc.share, f"in the logo ({round(lc.share * 100)}% of it)")
    for i, page in enumerate(snapshot.pages):
        page_w = 1.0 if i == 0 else 0.4  # the home page counts most
        where = "the home page" if i == 0 else urlsplit(page.url).path or page.url
        b = page.branding or {}
        colors = b.get("colors")
        if isinstance(colors, dict):
            for role, value in colors.items():
                add(value, ROLE_WEIGHT.get(str(role), 0.5) * page_w, f"{role} on {where}")
        components = b.get("components")
        if isinstance(components, dict):
            button = components.get("buttonPrimary")
            if isinstance(button, dict):
                add(button.get("background"), 4.0 * page_w, f"primary button on {where}")
                if button.get("background") in (None, "", "transparent"):  # an outlined button
                    add(button.get("borderColor"), 2.0 * page_w, f"primary button outline on {where}")
            second = components.get("buttonSecondary")
            if isinstance(second, dict):
                add(second.get("background"), 1.5 * page_w, f"secondary button on {where}")
        basic = b.get("basic")
        if isinstance(basic, dict):
            add(basic.get("theme_color"), 5.0 * page_w, f"theme colour of {where}")
            counts = basic.get("css_colours")
            if isinstance(counts, dict) and counts:
                top = max(int(v) for v in counts.values())
                for value, n in counts.items():
                    add(value, 3.0 * int(n) / top * page_w, f"used {n} times in the CSS of {where}")
    ranked = sorted(weights.items(), key=lambda kv: -kv[1])[:12]
    return [
        ColourCandidate(id=f"c{i + 1}", hex=h, evidence=evidence[h], weight=round(w, 2))
        for i, (h, w) in enumerate(ranked)
    ]


def _font_candidates(snapshot: CrawlSnapshot) -> list[FontCandidate]:
    seen: dict[str, FontCandidate] = {}
    score: dict[str, float] = {}

    def add(family: object, w: float, why: str, google: bool = False) -> None:
        if not isinstance(family, str) or not family.strip():
            return
        name = family.split(",")[0].strip().strip("'\"")
        key = name.lower()
        if key not in seen:
            seen[key] = FontCandidate(id="", family=name, evidence=[], google_font=google)
        c = seen[key]
        c.google_font = c.google_font or google
        if why not in c.evidence and len(c.evidence) < 4:
            c.evidence.append(why)
        score[key] = score.get(key, 0.0) + w

    for i, page in enumerate(snapshot.pages):
        where = "the home page" if i == 0 else urlsplit(page.url).path or page.url
        b = page.branding or {}
        typo = b.get("typography")
        if isinstance(typo, dict) and isinstance(typo.get("fontFamilies"), dict):
            for role, fam in typo["fontFamilies"].items():  # type: ignore[union-attr]
                add(fam, 3.0, f"{role} font on {where}")
        fonts = b.get("fonts")
        if isinstance(fonts, list):
            for item in fonts:  # type: ignore[union-attr]
                if isinstance(item, dict):
                    add(item.get("family"), 1.0, f"used on {where}")
        basic = b.get("basic")
        if isinstance(basic, dict):
            for fam in basic.get("google_fonts") or []:
                add(fam, 3.0, f"loaded from Google Fonts on {where}", google=True)
            for fam, n in (basic.get("css_fonts") or {}).items():
                add(fam, min(3.0, float(n)), f"in the CSS of {where}")
    out = sorted(seen.items(), key=lambda kv: -score.get(kv[0], 0.0))[:6]
    for i, (_k, c) in enumerate(out):
        c.id = f"f{i + 1}"
    return [c for _k, c in out]


def _logo_candidates(snapshot: CrawlSnapshot) -> list[LogoCandidate]:
    found: dict[str, LogoCandidate] = {}

    def add(url: object, score: float, why: str) -> None:
        if not isinstance(url, str) or not url.startswith(("http://", "https://")):
            return
        c = found.setdefault(url, LogoCandidate(id="", url=url, evidence=[], score=0))
        c.score += score
        if why not in c.evidence:
            c.evidence.append(why)

    for i, page in enumerate(snapshot.pages[:3]):
        w = 1.0 if i == 0 else 0.3
        b = page.branding or {}
        add(b.get("logo"), 5 * w, "measured logo")
        images = b.get("images")
        if isinstance(images, dict):
            add(images.get("logo"), 4 * w, "logo image")
            add(images.get("favicon"), 0.5 * w, "favicon")
        basic = b.get("basic")
        if isinstance(basic, dict):
            for u in basic.get("logo_imgs") or []:
                add(u, 3 * w, "image in the header or named logo")
            for u in basic.get("icons") or []:
                add(u, 0.8 * w, "site icon")
        for item in page.jsonld:
            logo = item.get("logo")
            add(
                logo.get("url") if isinstance(logo, dict) else logo,
                4 * w,
                "Organization logo in structured data",
            )
        add(page.og_image, 0.5 * w, "social sharing image")
    ranked = sorted(found.values(), key=lambda c: -c.score)[:5]
    for i, c in enumerate(ranked):
        c.id, c.score = f"l{i + 1}", round(c.score, 2)
    return ranked


MD_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
MD_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")


def _clean_line(line: str) -> str:
    line = MD_LINK.sub(r"\1", MD_IMAGE.sub("", line))
    line = re.sub(r"^[#>*\-+|\s]+|[*_`|]+", " ", line)
    return re.sub(r"\s+", " ", line).strip()


def _snippets(snapshot: CrawlSnapshot, uploads: Iterable[tuple[str, str, str]]) -> list[Snippet]:
    out: list[Snippet] = []
    seen: set[str] = set()

    def add(source: str, text: str) -> None:
        key = text.casefold()
        if len(text) < 12 or len(text) > 700 or key in seen or len(out) >= MAX_SNIPPETS:
            return
        if re.fullmatch(r"[\W\d_]+", text):
            return
        seen.add(key)
        out.append(Snippet(id=f"s{len(out) + 1}", source=source, text=text))

    for page in snapshot.pages:
        for block in re.split(r"\n\s*\n|\n(?=#)", page.markdown):
            add(page.url, _clean_line(" ".join(block.splitlines())))
    for filename, ref, text in uploads:
        for para in re.split(r"\n\s*\n", text):
            add(f"{filename}, {ref}", re.sub(r"\s+", " ", para).strip())
    return out


def _products(snapshot: CrawlSnapshot) -> list[MeasuredProduct]:
    out: list[MeasuredProduct] = []

    def money(v: object) -> str | None:
        if isinstance(v, dict):
            return str(v.get("formatted") or v.get("amount") or "") or None
        return None

    for page in snapshot.pages:
        p = page.product
        if isinstance(p, dict) and p.get("title"):
            variants = p.get("variants") if isinstance(p.get("variants"), list) else []
            first: dict[str, Any] = variants[0] if variants and isinstance(variants[0], dict) else {}  # type: ignore[index]
            images = first.get("images") if isinstance(first.get("images"), list) else []
            out.append(
                MeasuredProduct(
                    id="",
                    name=str(p["title"])[:160],
                    url=str(p.get("url") or page.url),
                    description=str(p.get("description") or "")[:800] or None,
                    price=money(first.get("price")),
                    image=str(images[0].get("url")) if images and isinstance(images[0], dict) else None,  # type: ignore[index,union-attr]
                )
            )
        for item in page.jsonld:
            if str(item.get("@type", "")).lower() != "product" or not item.get("name"):
                continue
            offers = item.get("offers")
            offer: dict[str, Any] = (
                offers[0]
                if isinstance(offers, list) and offers
                else offers
                if isinstance(offers, dict)
                else {}
            )  # type: ignore[assignment]
            price = offer.get("price")
            image = item.get("image")
            out.append(
                MeasuredProduct(
                    id="",
                    name=str(item["name"])[:160],
                    url=page.url,
                    description=str(item.get("description") or "")[:800] or None,
                    price=f"{offer.get('priceCurrency', '')} {price}".strip() if price else None,
                    image=str(image[0] if isinstance(image, list) and image else image) if image else None,
                )
            )
    unique: dict[str, MeasuredProduct] = {}
    for p in out:
        unique.setdefault(p.name.casefold(), p)
    products = list(unique.values())[:30]
    for i, p in enumerate(products):
        p.id = f"p{i + 1}"
    return products


SOCIAL = re.compile(
    r"https?://(www\.)?(instagram|facebook|tiktok|linkedin|youtube|xiaohongshu)\.com/[^\s)\"'>]+", re.I
)
PHONE = re.compile(r"(?:\+65[\s-]?)?[689]\d{3}[\s-]?\d{4}")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


def _facts(snapshot: CrawlSnapshot) -> dict[str, list[str]]:
    facts: dict[str, set[str]] = {"social": set(), "phone": set(), "email": set(), "address": set()}
    for page in snapshot.pages:
        for link in page.links:
            if SOCIAL.match(link):
                facts["social"].add(link.split("?")[0].rstrip("/"))
        text = page.markdown
        facts["phone"].update(m.group(0).strip() for m in PHONE.finditer(text))
        facts["email"].update(
            m.group(0) for m in EMAIL.finditer(text) if not m.group(0).endswith((".png", ".jpg"))
        )
        for item in page.jsonld:
            for k in ("telephone", "email"):
                if isinstance(item.get(k), str):
                    facts["phone" if k == "telephone" else "email"].add(str(item[k]))
            addr = item.get("address")
            if isinstance(addr, dict):
                facts["address"].add(
                    ", ".join(str(addr[k]) for k in ("streetAddress", "postalCode") if addr.get(k))
                )
            same = item.get("sameAs")
            if isinstance(same, list):
                facts["social"].update(str(s) for s in same if isinstance(s, str))
    return {k: sorted(v)[:8] for k, v in facts.items() if v}


def measure(snapshot: CrawlSnapshot, uploads: Iterable[tuple[str, str, str]] = ()) -> BrandMeasurements:
    snippets = _snippets(snapshot, uploads)
    return BrandMeasurements(
        site=snapshot.site,
        colours=_colour_candidates(snapshot),
        fonts=_font_candidates(snapshot),
        logos=_logo_candidates(snapshot),
        snippets=snippets,
        products=_products(snapshot),
        facts=_facts(snapshot),
        word_count=sum(len(s.text.split()) for s in snippets),
    )


# --- interpret (one typed LLM call) and the checks after it ----------------------------------


def build_context(m: BrandMeasurements) -> str:
    colours = "\n".join(f"- {c.id}: {c.hex} ({'; '.join(c.evidence)}; weight {c.weight})" for c in m.colours)
    fonts = "\n".join(f"- {f.id}: {f.family} ({'; '.join(f.evidence)})" for f in m.fonts)
    logos = "\n".join(f"- {lg.id}: {lg.url} ({'; '.join(lg.evidence)})" for lg in m.logos)
    products = "\n".join(
        f"- {p.id}: {p.name}"
        + (f", {p.price}" if p.price else "")
        + (f": {p.description[:200]}" if p.description else "")
        for p in m.products
    )
    snippets = "\n".join(f"[{s.id}] ({s.source}) {s.text}" for s in m.snippets)
    facts = "\n".join(f"- {k}: {', '.join(v)}" for k, v in m.facts.items())
    return (
        f"Website: {m.site} ({m.word_count} words of copy found)\n\n"
        f"Measured colour candidates:\n{colours or '- none'}\n\n"
        f"Measured font candidates:\n{fonts or '- none'}\n\n"
        f"Logo candidates:\n{logos or '- none'}\n\n"
        f"Contact facts found:\n{facts or '- none'}\n\n"
        f"Products found in structured data:\n{products or '- none'}\n\n"
        "The client's own words, as numbered snippets:\n\n"
        + quote_untrusted(snippets or "(no copy found)", source=m.site)
    )


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s).translate(
        str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-"})
    )
    return re.sub(r"\s+", " ", s.casefold()).strip(" .,;:!?\"'")


def assemble(
    raw: BrandInterpretation, m: BrandMeasurements
) -> tuple[BrandKit, CompanyProfile, list[OfferingKit]]:
    """Keep only what the measurements support; mark the rest unverified (ADR-0009 grounding rules)."""
    colours = {c.id: c for c in m.colours}
    fonts = {f.id: f for f in m.fonts}
    logos = {lg.id: lg for lg in m.logos}
    snippets = {s.id: s for s in m.snippets}
    products = {p.id: p for p in m.products}

    picked = [
        BrandColour(hex=colours[c.candidate_id].hex, role=c.role)
        for c in raw.colours
        if c.candidate_id in colours
    ]
    if not picked and m.colours:  # the model chose nothing valid: fall back to the strongest measurements
        picked = [
            BrandColour(hex=c.hex, role=r)
            for c, r in zip(m.colours, ("primary", "secondary", "accent"), strict=False)
        ]
    unique_colours: list[BrandColour] = []
    for c in picked:
        if not any(u.hex == c.hex for u in unique_colours):
            unique_colours.append(c)
    kit_fonts: list[BrandFont] = []
    for f in raw.fonts:
        cand = fonts.get(f.candidate_id)
        if cand and not any(k.family == cand.family and k.role == f.role for k in kit_fonts):
            kit_fonts.append(BrandFont(family=cand.family, role=f.role, google_font=cand.google_font))
    logo_c = logos.get(raw.logo_candidate_id or "") or (
        m.logos[0] if m.logos and m.logos[0].score >= 3 else None
    )
    examples = [
        Example(snippet_id=e.snippet_id, quote=e.quote)
        for e in raw.tone_examples
        if e.snippet_id in snippets
        and _norm(e.quote)
        and _norm(e.quote) in _norm(snippets[e.snippet_id].text)
    ]
    kit = BrandKit(
        colours=unique_colours[:10],
        fonts=kit_fonts,
        logo=BrandLogo(source_url=logo_c.url) if logo_c else None,
        logo_missing=logo_c is None,
        tone_descriptors=raw.tone_descriptors,
        tone_examples=examples,
        tone_low_confidence=m.word_count < THIN_SITE_WORDS or not examples,
        visual_style=raw.visual_style,
        dos=raw.dos,
        donts=raw.donts,
    )

    def cited(ids: list[str]) -> list[str]:
        return [i for i in ids if i in snippets]

    usps = [
        u.model_copy(update={"snippet_ids": cited(u.snippet_ids), "verified": bool(cited(u.snippet_ids))})
        for u in raw.usps
    ]
    facts = [
        f.model_copy(update={"snippet_ids": cited(f.snippet_ids), "verified": bool(cited(f.snippet_ids))})
        for f in raw.facts
    ]
    profile = CompanyProfile(
        name=raw.company_name,
        description=raw.company_description,
        website=m.site,
        usps=usps,
        facts=facts,
        audiences=raw.audiences,
        social=m.facts.get("social", [])[:8],
        questions=raw.questions,
    )
    offerings: list[OfferingKit] = []
    for o in raw.offerings:
        ids = cited(o.snippet_ids)
        product = products.get(o.product_id or "")
        offerings.append(
            OfferingKit(
                **o.model_dump(exclude={"snippet_ids", "verified", "product_id"}),
                product_id=product.id if product else None,
                snippet_ids=ids,
                verified=bool(ids or product),
                image_url=product.image if product else None,
                source_url=product.url if product else (snippets[ids[0]].source if ids else None),
            )
        )
    return kit, profile, offerings


def social_summary(body: dict[str, Any]) -> str:
    """A social profile as a short block for the brand interpretation (captions stay quoted)."""
    if not body.get("read_ok"):
        who = f"{body.get('platform', '').capitalize()} {body.get('handle', '')}"
        return f"{who}: {body.get('note', 'not read')}"
    ins = body.get("insights") or {}
    captions = "\n".join(
        f"- {p.get('caption', '')}" for p in body.get("recent_posts", [])[:8] if p.get("caption")
    )
    lines = [
        f"{body.get('platform', '').capitalize()} {body.get('handle', '')}: "
        f"{body.get('followers') or 'unknown'} followers, {body.get('post_count') or 'unknown'} posts.",
        f"Themes: {', '.join(ins.get('themes', []))}" if ins.get("themes") else "",
        f"Visual style on social: {ins.get('visual_style', '')}" if ins.get("visual_style") else "",
        f"Tone on social: {ins.get('tone', '')}" if ins.get("tone") else "",
        f"Audience signals: {ins.get('audience_signals', '')}" if ins.get("audience_signals") else "",
    ]
    text = "\n".join(x for x in lines if x)
    if captions:
        text += "\n" + quote_untrusted(captions, source=str(body.get("url", "social")))
    return text


def interpret(
    m: BrandMeasurements, *, client: str, meter: Meter, routing: Routing | None = None, extra: str = ""
) -> tuple[BrandKit, CompanyProfile, list[OfferingKit], Any]:
    result = call_structured(
        BrandInterpretation,
        step="brand.interpret",
        prompt=get_prompt("brand.interpret"),
        system_values={"client": client},
        user=build_context(m)
        + (f"\n\nWhat the client's public social profiles show:\n{extra}" if extra else ""),
        meter=meter,
        max_output_tokens=8000,
        routing=routing,
    )
    kit, profile, offerings = assemble(result.value, m)
    return kit, profile, offerings, result


# --- the steps -------------------------------------------------------------------------------


def _workspace(ctx: StepContext) -> Workspace:
    with ctx.sessions() as s:
        ws = s.get(Workspace, ctx.workspace_id)
        if ws is None:
            raise CrawlFailed("the client was not found")
        s.expunge(ws)
        return ws


def _latest(ctx: StepContext, kind: str) -> dict[str, Any]:
    found = ctx.run_artifacts(kind)
    if not found:
        raise LookupError(f"no {kind} in this run")
    return found[-1].body


@step("ingest.crawl", on_success="crawl_ready", timeout_s=900)
def crawl_step(ctx: StepContext) -> StepOutput:
    ws = _workspace(ctx)
    if not ws.website_url:
        raise CrawlFailed("This client has no website address. Add it on the client page.")
    # What the screen shows while this runs (the brand page and the assistant's card).
    tally = Tally(ctx, 0, f"Reading {ws.website_url}")
    snapshot: CrawlSnapshot | None = None
    if _has_firecrawl_key():
        price = usd_per_credit()

        def meter(label: str, credits: int) -> None:
            ctx.meter(
                call_key=ctx.call_key(f"firecrawl:{label}"),
                provider="firecrawl",
                endpoint=label.split(":")[0],
                units=credits,
                unit_type="credits",
                cost_usd_micros=round(credits * price * 1_000_000),
                funding_source="agency",
            )

        try:
            snapshot = crawl_with_firecrawl(ws.website_url, firecrawl_client(), meter)
        except FirecrawlError:
            snapshot = None  # the basic crawler tries next, and says so in the snapshot
    if snapshot is None:
        tally.say(f"Reading {ws.website_url} without Firecrawl")
        snapshot = crawl_basic(ws.website_url, fetcher())
    snapshot = add_logo_colours(snapshot, fetcher())
    pages = [p.url for p in snapshot.pages]
    tally.total = tally.done = len(pages)
    tally.items = [urlsplit(u).path or "/" for u in pages][-12:]
    tally.say(
        f"Read {len(pages)} page{'' if len(pages) == 1 else 's'}"
        + (" without Firecrawl" if snapshot.crawler == "basic" else "")
    )
    return StepOutput([NewArtifact(kind="CrawlSnapshot", body=snapshot.model_dump(mode="json"))])


@step("brand.measure", on_success="measured")
def measure_step(ctx: StepContext) -> StepOutput:
    snapshot = CrawlSnapshot.model_validate(_latest(ctx, "CrawlSnapshot"))
    tally = Tally(ctx, 0, "Measuring colours, fonts and logos")
    with ctx.sessions() as s:
        rows = s.scalars(
            select(Upload).where(Upload.workspace_id == ctx.workspace_id, Upload.purpose == "brand")
        ).all()
        uploads = [(u.filename, seg["ref"], seg["text"]) for u in rows for seg in (u.segments or [])]
    m = measure(snapshot, uploads)
    tally.items = [c.hex for c in m.colours[:6]] + [f.family for f in m.fonts[:3]]
    tally.say(
        f"{len(m.colours)} colours, {len(m.fonts)} fonts, {len(m.logos)} logo"
        f"{'' if len(m.logos) == 1 else 's'} and {len(m.products)} products found"
    )
    return StepOutput([NewArtifact(kind="BrandMeasurements", body=m.model_dump(mode="json"))])


@step("brand.interpret", on_success="library_ready")
def interpret_step(ctx: StepContext) -> StepOutput:
    ws = _workspace(ctx)
    m = BrandMeasurements.model_validate(_latest(ctx, "BrandMeasurements"))
    social = "\n\n".join(social_summary(a.body) for a in ctx.run_artifacts("SocialProfile"))
    tally = Tally(ctx, 0, "Writing the brand kit, company profile and products")
    kit, profile, offerings, result = interpret(m, client=ws.name, meter=step_meter(ctx), extra=social)
    tally.items = [o.name for o in offerings][:12]
    tally.say(
        f"Brand kit, company profile and {len(offerings)} product{'' if len(offerings) == 1 else 's'} written"
    )
    kit = _with_logo(ctx, kit)
    prompt_name, _, prompt_version = result.prompt_ref.partition("@")
    common: dict[str, Any] = {
        "prompt_name": prompt_name,
        "prompt_version": prompt_version,
        "model_provider": result.model.provider,
        "model_id": result.model.model_id,
    }
    arts = [
        NewArtifact(
            kind="BrandKit",
            body=kit.model_dump(mode="json"),
            cost_usd_micros=result.cost_usd_micros,
            duration_ms=result.duration_ms,
            **common,
        ),
        NewArtifact(kind="CompanyProfile", body=profile.model_dump(mode="json"), **common),
        *(NewArtifact(kind="OfferingKit", body=o.model_dump(mode="json"), **common) for o in offerings),
    ]
    return StepOutput(arts)


LOGO_MIMES = ("image/png", "image/jpeg", "image/webp", "image/svg+xml", "image/gif")


def _with_logo(ctx: StepContext, kit: BrandKit) -> BrandKit:
    """Prefer a logo staff uploaded; otherwise keep a copy of the chosen one in Athena's store."""
    from athena.storage import put_blob

    with ctx.sessions.begin() as s:
        uploaded = s.scalars(
            select(Upload)
            .where(Upload.workspace_id == ctx.workspace_id, Upload.purpose == "brand", Upload.kind == "image")
            .order_by(Upload.created_at.desc())
        ).all()
        logo_upload = next((u for u in uploaded if "logo" in u.filename.lower()), None)
        if logo_upload is not None:
            logo = BrandLogo(
                source_url=f"upload:{logo_upload.filename}",
                blob_sha256=logo_upload.blob_sha256.hex(),
                mime=logo_upload.mime,
                origin="uploaded",
            )
            return kit.model_copy(update={"logo": logo, "logo_missing": False})
        if kit.logo is None:
            return kit
        try:
            r = fetcher().get(kit.logo.source_url)
        except (FetchBlocked, FetchFailed):
            return kit
        mime = r.content_type.split(";")[0].strip().lower()
        if r.status >= 400 or mime not in LOGO_MIMES or not r.content:
            return kit
        stored = put_blob(s, r.content, mime, tenant_id=ctx.tenant_id)
        logo = kit.logo.model_copy(update={"blob_sha256": stored.hex, "mime": mime})
        return kit.model_copy(update={"logo": logo})


def library_diff(
    old_kit: BrandKit,
    old_profile: CompanyProfile,
    old_offerings: list[OfferingKit],
    new_kit: BrandKit,
    new_profile: CompanyProfile,
    new_offerings: list[OfferingKit],
) -> LibraryDiff:
    """What a fresh build found that differs from the confirmed library, for field-by-field review."""
    d = LibraryDiff()
    before: dict[str, ColourRole] = {c.hex: c.role for c in old_kit.colours}
    after: dict[str, ColourRole] = {c.hex: c.role for c in new_kit.colours}
    for hex_, role in after.items():
        if hex_ not in before:
            d.colours.append(ColourChange(hex=hex_, change="added", role=role))
        elif before[hex_] != role:
            d.colours.append(ColourChange(hex=hex_, change="changed", role=role, before=before[hex_]))
    d.colours += [
        ColourChange(hex=h, change="removed", before=r) for h, r in before.items() if h not in after
    ]
    fb = {f.family.lower(): f for f in old_kit.fonts}
    fa = {f.family.lower(): f for f in new_kit.fonts}
    for key, f in fa.items():
        if key not in fb:
            d.fonts.append(FontChange(family=f.family, change="added", role=f.role))
        elif fb[key].role != f.role:
            d.fonts.append(FontChange(family=f.family, change="changed", role=f.role, before=fb[key].role))
    d.fonts += [
        FontChange(family=f.family, change="removed", before=f.role) for k, f in fb.items() if k not in fa
    ]
    d.logo_before = old_kit.logo.source_url if old_kit.logo else None
    d.logo_after = new_kit.logo.source_url if new_kit.logo else None
    d.logo_changed = (
        bool(d.logo_after)
        and d.logo_after != d.logo_before
        and (old_kit.logo is None or old_kit.logo.origin != "uploaded")
    )
    ob = {o.name.casefold(): o for o in old_offerings}
    oa = {o.name.casefold(): o for o in new_offerings}
    for key, o in oa.items():
        if key not in ob:
            d.offerings.append(OfferingChange(name=o.name, change="added", price=o.price))
        elif (ob[key].price or "") != (o.price or ""):
            d.offerings.append(
                OfferingChange(name=o.name, change="changed", price=o.price, before=ob[key].price)
            )
    d.offerings += [
        OfferingChange(name=o.name, change="removed", before=o.price) for k, o in ob.items() if k not in oa
    ]
    d.description_changed = _norm(old_profile.description) != _norm(new_profile.description)
    return d
