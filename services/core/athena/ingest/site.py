"""Reading a web page without a browser: links, metadata, JSON-LD, CSS colours and fonts.

Used by the basic crawler (no Firecrawl key, or Firecrawl failed) and to pick pages. The page is
untrusted: nothing here executes it, and its text only ever reaches a prompt as quoted data.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qs, unquote, urljoin, urlsplit

HEX = re.compile(r"#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b")
RGB = re.compile(r"rgba?\(\s*(\d{1,3})[\s,]+(\d{1,3})[\s,]+(\d{1,3})")
FONT_FAMILY = re.compile(r"font-family\s*:\s*([^;}{]+)", re.I)
GENERIC_FONTS = {
    "serif", "sans-serif", "monospace", "cursive", "fantasy", "system-ui", "inherit", "initial",
    "-apple-system", "blinkmacsystemfont", "ui-sans-serif", "ui-serif", "ui-monospace", "unset",
    "segoe ui", "helvetica neue", "helvetica", "arial", "apple color emoji", "segoe ui emoji",
    "segoe ui symbol", "noto color emoji", "var",
}  # fmt: skip


def norm_hex(value: str) -> str:
    v = value.lower().lstrip("#")
    if len(v) == 3:
        v = "".join(c * 2 for c in v)
    return f"#{v}"


def css_colours(css: str) -> Counter[str]:
    out: Counter[str] = Counter(norm_hex(m.group(0)) for m in HEX.finditer(css))
    for m in RGB.finditer(css):
        r, g, b = (min(255, int(x)) for x in m.groups())
        out[f"#{r:02x}{g:02x}{b:02x}"] += 1
    return out


def css_fonts(css: str) -> Counter[str]:
    out: Counter[str] = Counter()
    for m in FONT_FAMILY.finditer(css):
        first = m.group(1).split(",")[0].strip().strip("'\"").strip()
        if first and first.lower() not in GENERIC_FONTS and not first.startswith("var("):
            out[first] += 1
    return out


def google_font_families(href: str) -> list[str]:
    q = parse_qs(urlsplit(href).query)
    fams: list[str] = []
    for raw in q.get("family", []):
        for part in raw.split("|"):
            name = unquote(part.split(":")[0]).replace("+", " ").strip()
            if name:
                fams.append(name)
    return fams


@dataclass
class PageInfo:
    url: str
    title: str = ""
    description: str = ""
    og_image: str | None = None
    theme_color: str | None = None
    links: list[str] = field(default_factory=list[str])
    stylesheets: list[str] = field(default_factory=list[str])
    google_fonts: list[str] = field(default_factory=list[str])
    icons: list[str] = field(default_factory=list[str])
    logo_imgs: list[str] = field(default_factory=list[str])
    jsonld: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    css: str = ""
    text_blocks: list[str] = field(default_factory=list[str])


class _Parser(HTMLParser):
    BLOCK = {"p", "h1", "h2", "h3", "h4", "li", "blockquote", "figcaption", "button", "td", "dd"}
    SKIP = {"script", "style", "noscript", "svg", "template", "nav", "footer"}

    def __init__(self, url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.info = PageInfo(url)
        self._in_title = False
        self._skip = 0
        self._script_type: str | None = None
        self._script = ""
        self._style = False
        self._block: list[str] | None = None
        self._header = 0

    def _abs(self, href: str) -> str:
        return urljoin(self.info.url, href.strip())

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "title":
            self._in_title = True
        elif tag == "meta":
            name = (a.get("name") or a.get("property") or "").lower()
            if name in ("description", "og:description") and not self.info.description:
                self.info.description = a.get("content", "")[:500]
            elif name == "og:image" and a.get("content"):
                self.info.og_image = self._abs(a["content"])
            elif name == "theme-color" and HEX.fullmatch(a.get("content", "").strip()):
                self.info.theme_color = norm_hex(a["content"].strip())
        elif tag == "link":
            rel = a.get("rel", "").lower()
            href = a.get("href", "")
            if "stylesheet" in rel and href:
                self.info.stylesheets.append(self._abs(href))
                if "fonts.googleapis.com" in href:
                    self.info.google_fonts += google_font_families(href)
            if "icon" in rel and href:
                self.info.icons.append(self._abs(href))
        elif tag == "a" and a.get("href"):
            self.info.links.append(self._abs(a["href"]))
        elif tag == "img":
            hint = " ".join([a.get("alt", ""), a.get("src", ""), a.get("class", ""), a.get("id", "")]).lower()
            if a.get("src") and ("logo" in hint or self._header):
                self.info.logo_imgs.append(self._abs(a["src"]))
        elif tag == "header":
            self._header += 1
        if tag == "script":
            self._script_type = a.get("type", "").lower()
            self._script = ""
        if tag == "style":
            self._style = True
        if a.get("style"):
            self.info.css += f"\n{a['style']};"
        if tag in self.SKIP:
            self._skip += 1
        if tag in self.BLOCK and not self._skip:
            self._block = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
        elif tag == "header":
            self._header = max(0, self._header - 1)
        if tag == "script":
            if self._script_type == "application/ld+json":
                self._jsonld(self._script)
            self._script_type = None
        if tag == "style":
            self._style = False
        if tag in self.SKIP:
            self._skip = max(0, self._skip - 1)
        if tag in self.BLOCK and self._block is not None:
            text = re.sub(r"\s+", " ", "".join(self._block)).strip()
            if len(text) > 2:
                self.info.text_blocks.append(text)
            self._block = None

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.info.title += data.strip()
        if self._script_type is not None:
            self._script += data
            return
        if self._style:
            self.info.css += data
            return
        if self._block is not None and not self._skip:
            self._block.append(data)

    def _jsonld(self, raw: str) -> None:
        try:
            data = json.loads(raw)
        except ValueError:
            return
        items = data if isinstance(data, list) else [data]
        for item in items:
            if isinstance(item, dict):
                graph = item.get("@graph")
                if isinstance(graph, list):
                    self.info.jsonld += [g for g in graph if isinstance(g, dict)]
                else:
                    self.info.jsonld.append(item)


def parse_page(url: str, html: str) -> PageInfo:
    p = _Parser(url)
    p.feed(html)
    p.close()
    return p.info


# --- choosing pages (ADR-0009: at most 12, deterministic) ------------------------------------

SKIP_PATH = re.compile(
    r"(login|signin|sign-in|account|cart|checkout|basket|wishlist|privacy|terms|cookie|policy|"
    r"refund|shipping|returns|careers|jobs|tag/|tags/|author/|page/\d|feed|wp-json|cdn-cgi|\?)",
    re.I,
)
FILE_EXT = re.compile(r"\.(pdf|jpe?g|png|gif|webp|svg|zip|mp4|mov|xml|css|js|ico)$", re.I)
WANTED: list[tuple[str, re.Pattern[str], int]] = [
    ("about", re.compile(r"about|our-story|story|who-we-are|company", re.I), 1),
    ("offer", re.compile(r"product|shop|store|menu|collection|service|catalog|treatment|pric", re.I), 6),
    ("contact", re.compile(r"contact|location|visit|find-us|outlets?", re.I), 1),
    ("news", re.compile(r"blog|news|journal|press|stories", re.I), 1),
]  # fmt: skip


def same_site(a: str, b: str) -> bool:
    ha, hb = urlsplit(a).hostname or "", urlsplit(b).hostname or ""
    return ha.removeprefix("www.") == hb.removeprefix("www.")


def select_pages(site: str, urls: list[str], *, max_pages: int = 12) -> list[str]:
    """Home first, then about, products or services (up to 6), contact and one news page."""
    home = site if site.endswith("/") else site + "/"
    clean: list[str] = []
    for u in urls:
        u = u.split("#")[0]
        path = urlsplit(u).path or "/"
        if not same_site(u, home) or SKIP_PATH.search(u) or FILE_EXT.search(path) or path in ("", "/"):
            continue
        if u.rstrip("/") not in {c.rstrip("/") for c in clean}:
            clean.append(u)
    clean.sort(key=lambda u: (urlsplit(u).path.count("/"), len(u), u))
    chosen = [home]
    for _name, pattern, limit in WANTED:
        for u in [c for c in clean if pattern.search(urlsplit(c).path)][:limit]:
            if u not in chosen and len(chosen) < max_pages:
                chosen.append(u)
    for u in clean:  # fill with the shallowest remaining pages
        if len(chosen) >= min(max_pages, 6):
            break
        if u not in chosen:
            chosen.append(u)
    return chosen[:max_pages]
