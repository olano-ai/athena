"""Posts from supplied photos (ADR-0037, ADR-0013, ADR-0040): crop, composite, QA, through the API."""

import io
import re
import uuid
from collections.abc import Iterable, Iterator

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from athena.api import routes_posts
from athena.orchestration import runner
from athena.renderers.compose import contrast, families, render
from athena.schemas.production import SIZES, BrandTokens, TextLayers
from athena.steps.production import prepare_plate, smart_crop
from tests.test_clients import _new, client  # noqa: F401  (fixture)

BRAND = BrandTokens(
    primary="#b5452b", secondary="#f6efe2", accent="#f0c419", background="#ffffff", text="#2b2b2b"
)
TEXT = TextLayers(
    headline="Pineapple tarts, rolled by hand since 1987",
    subline="Thirty tarts and a tin of love letters, delivered for Chinese New Year.",
    cta="Order the hamper",
    badge="$58",
)


@pytest.fixture(autouse=True, scope="module")
def _one_browser() -> Iterator[None]:
    """One Chromium for every render in this module, instead of one per picture (CI time)."""
    from athena.renderers.compose import reuse_browser

    with reuse_browser():
        yield


def _photo(w: int = 1600, h: int = 1200, detail_right: bool = True) -> bytes:
    img = Image.new("RGB", (w, h), "#e9d8b8")
    d = ImageDraw.Draw(img)
    x0 = w * 2 // 3 if detail_right else 0
    for i in range(0, h, 12):  # busy stripes: the "subject"
        d.line([(x0, i), (x0 + w // 3, i + 6)], fill="#3a2a1a", width=3)
    buf = io.BytesIO()
    img.save(buf, "JPEG")
    return buf.getvalue()


def test_the_crop_follows_the_detail() -> None:
    img = Image.open(io.BytesIO(_photo()))
    x, y, cw, ch = smart_crop(img, "9:16")
    assert (cw, ch) == (675, 1200) and y == 0
    assert x > (1600 - 675) // 2  # moved towards the stripes on the right
    data, plate = prepare_plate(_photo(), "4:5")
    assert (plate.width, plate.height) == SIZES["4:5"] and plate.upscaled is True  # 960 px wide, enlarged
    assert Image.open(io.BytesIO(data)).size == (1080, 1350)


@pytest.mark.parametrize("family", sorted(families()))
def test_every_family_fits_and_passes_contrast_at_every_ratio(family: str) -> None:
    fam = families()[family]
    plate = (_photo(), "image/jpeg")
    for ratio in fam.ratios:
        r = render(fam, ratio, TEXT, BRAND, plate)
        assert r.overflow == [], (family, ratio, r.sizes)
        assert Image.open(io.BytesIO(r.png)).size == SIZES[ratio]
        for p in r.contrast_pairs:
            assert p["ratio"] >= (3.0 if p["large"] else 4.5), (family, ratio, p)


def test_text_colours_follow_the_brand_and_stay_readable() -> None:
    pale = BrandTokens(primary="#f6e7a1", accent="#fff3c4")  # a pale brand colour needs dark text
    r = render(families()["brand-panel"], "1:1", TEXT, pale, (_photo(), "image/jpeg"))
    assert r.colours["on-primary"] == "#111111" and contrast("#111111", "#f6e7a1") >= 4.5


def test_text_that_cannot_fit_is_reported() -> None:
    long = TextLayers(headline="W" * 30 + " " + "W" * 30 + " " + "W" * 28, subline="x " * 79)
    r = render(families()["framed"], "16:9", long, BRAND, (_photo(), "image/jpeg"))
    assert r.overflow


# --- through the API and the run engine -------------------------------------------------------


@pytest.fixture
def inline(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    def run_now(ids: Iterable[uuid.UUID]) -> None:
        for i in list(ids):
            run_now(runner.execute(i, worker_id="test").enqueue)

    monkeypatch.setattr(routes_posts, "enqueue", run_now)
    yield


def _upload(c: TestClient, client_id: str, photo: bytes) -> str:
    r = c.post(
        f"/api/clients/{client_id}/files",
        data={"purpose": "media", "rights_attested": "true", "shows_people": "false"},
        files={"file": ("tarts.jpg", photo, "image/jpeg")},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_a_post_from_a_photo_in_two_ratios(client: TestClient, inline: None) -> None:  # noqa: F811
    k = _new(client, "Tart Studio")
    fid = _upload(client, k["id"], _photo())
    assert {x["name"] for x in client.get("/api/layouts").json()} == set(families())
    r = client.post(
        f"/api/clients/{k['id']}/posts",
        json={"file_id": fid, "ratios": ["1:1", "9:16"], "family": "bottom-scrim", "text": TEXT.model_dump()},
    )
    assert r.status_code == 202, r.text
    p = client.get(f"/api/posts/{r.json()['id']}").json()
    assert p["state"] == "review", p
    assert [i["ratio"] for i in p["items"]] == ["1:1", "9:16"]
    for item in p["items"]:
        assert item["state"] == "ready" and item["url"] and item["qa"]["passed"], item
        assert {c["name"] for c in item["qa"]["checks"]} >= {"technical", "contrast", "text_fits", "claims"}
    assert (p["items"][1]["width"], p["items"][1]["height"]) == (1080, 1920)
    assert client.post(f"/api/posts/{p['id']}/approve").json()["state"] == "approved"
    assert client.get(f"/api/clients/{k['id']}/posts").json()[0]["headline"] == TEXT.headline


def test_a_photo_too_small_needs_attention_and_says_why(client: TestClient, inline: None) -> None:  # noqa: F811
    k = _new(client, "Small Photo Bakery")
    fid = _upload(client, k["id"], _photo(400, 300))
    r = client.post(
        f"/api/clients/{k['id']}/posts",
        json={"file_id": fid, "ratios": ["4:5"], "family": "corner-card", "text": TEXT.model_dump()},
    )
    item = client.get(f"/api/posts/{r.json()['id']}").json()["items"][0]
    assert item["state"] == "needs_attention"
    tech = next(c for c in item["qa"]["checks"] if c["name"] == "technical")
    assert not tech["passed"] and "too small" in tech["detail"]


def test_requests_are_checked(client: TestClient) -> None:  # noqa: F811
    k = _new(client, "Checked Requests Co")
    fid = _upload(client, k["id"], _photo())
    url = f"/api/clients/{k['id']}/posts"
    body = {"file_id": fid, "ratios": ["1:1"], "family": "nope", "text": TEXT.model_dump()}
    assert client.post(url, json=body).status_code == 422
    body["family"], body["file_id"] = "framed", str(uuid.uuid4())
    assert client.post(url, json=body).status_code == 404
    assert client.get("/api/posts/not-a-run").status_code == 404


def test_a_failed_picture_can_be_tried_again_with_another_photo(
    client: TestClient,  # noqa: F811
    inline: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from athena.api import routes_assets
    from athena.storage.blobs import BlobMissing

    monkeypatch.setattr(routes_assets, "enqueue", routes_posts.enqueue)  # the inline runner
    k = _new(client, "Retry Bakery")
    small = _upload(client, k["id"], _photo(400, 300))
    r = client.post(
        f"/api/clients/{k['id']}/posts",
        json={"file_id": small, "ratios": ["4:5"], "family": "corner-card", "text": TEXT.model_dump()},
    )
    post = r.json()["id"]
    [item] = client.get(f"/api/posts/{post}").json()["items"]
    assert item["state"] == "needs_attention"

    # A photo the store has lost is reported before anything starts, in words staff can act on.
    big = _upload(client, k["id"], _photo())

    class Lost:
        def get(self, key: str) -> bytes:
            raise BlobMissing(key)

    real_store = routes_assets.get_store
    monkeypatch.setattr(routes_assets, "get_store", lambda: Lost())
    lost = client.post(f"/api/items/{item['id']}/retry", json={"photo_file_id": big})
    assert lost.status_code == 409 and "missing from file storage" in lost.json()["detail"]
    monkeypatch.setattr(routes_assets, "get_store", real_store)

    other = _new(client, "Someone Else")
    theirs = _upload(client, other["id"], _photo())
    assert client.post(f"/api/items/{item['id']}/retry", json={"photo_file_id": theirs}).status_code == 422

    again = client.post(f"/api/items/{item['id']}/retry", json={"photo_file_id": big})
    assert again.status_code == 202, again.text
    assert again.json()["version"] == 2
    [now] = client.get(f"/api/posts/{post}").json()["items"]  # the new version replaces the failed one
    assert now["id"] == again.json()["work_item_id"] and now["state"] == "ready" and now["url"]
    assert client.post(f"/api/items/{now['id']}/retry", json={}).status_code == 409  # only failed ones


def test_old_raw_storage_errors_read_as_what_to_do() -> None:
    from athena.storage.blobs import MISSING_FILE_MESSAGE, readable_error

    raw = "An error occurred (NoSuchKey) when calling the GetObject operation: None"
    assert readable_error(raw) == MISSING_FILE_MESSAGE and "Try again" in MISSING_FILE_MESSAGE
    assert readable_error("text did not fit") == "text did not fit" and readable_error(None) is None


# --- the layout system (ADR-0040): every family, every ratio, short and long copy -----------------

SHORT = TextLayers(headline="Open late on Fridays", cta="Come by")
LONG = TextLayers(
    headline="Thirty-six hours of fermentation, one honest loaf, and a bakery that opens before the sun",
    subline="Everything we bake is mixed, shaped and proved by hand in Tiong Bahru. "
    "Come early; the sourdough goes first.",
    cta="Find the bakery",
    badge="$58",
    legal="While stocks last. One free pastry per table of three or more. Not valid with other offers.",
)


def _logo(colour: str) -> bytes:
    img = Image.new("RGBA", (400, 120), (0, 0, 0, 0))
    ImageDraw.Draw(img).rounded_rectangle([0, 20, 400, 100], radius=20, fill=colour)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


@pytest.mark.parametrize("copy", [SHORT, LONG], ids=["short", "long"])
@pytest.mark.parametrize("family", sorted(families()))
def test_every_family_fits_short_and_long_copy_with_a_logo(family: str, copy: TextLayers) -> None:
    fam = families()[family]
    for ratio in fam.ratios:
        r = render(fam, ratio, copy, BRAND, (_photo(), "image/jpeg"), (_logo("#2a1a10"), "image/png"))
        assert r.overflow == [], (family, ratio, r.sizes)
        for p in r.contrast_pairs:
            assert p["ratio"] >= (3.0 if p["large"] else 4.5), (family, ratio, p)


# A serif as tall as DM Serif Display or Playfair Display, made from a system font so no download is needed.
TALL_FONT = (
    '@font-face { font-family: "Tall"; src: local("Liberation Sans"), local("DejaVu Sans"), local("Arial"); '
    "ascent-override: 104%; descent-override: 34%; line-gap-override: 0%; }"
)


@pytest.mark.parametrize("family", sorted(families()))
def test_a_short_headline_stays_large_in_a_tall_font(family: str) -> None:
    fam = families()[family]
    largest = re.search(r'data-slot="headline" data-fit data-max="(\d+)"', fam.template)
    assert largest
    brand = BRAND.model_copy(update={"heading_font": "Tall"})
    alone = TextLayers(headline="Open late on Fridays")
    for ratio in fam.ratios:
        for copy in (SHORT, alone):
            r = render(fam, ratio, copy, brand, (_photo(), "image/jpeg"), extra_css=TALL_FONT)
            assert r.overflow == [], (family, ratio, r.sizes)
            assert r.sizes["headline"] == int(largest[1]), (family, ratio, r.sizes)


def test_a_price_sticker_stays_large_in_a_tall_font() -> None:
    fam = families()["offer-sticker"]
    brand = BRAND.model_copy(update={"heading_font": "Tall"})
    for ratio in fam.ratios:
        r = render(fam, ratio, TEXT, brand, (_photo(), "image/jpeg"), extra_css=TALL_FONT)
        assert r.overflow == [] and r.sizes["badge"] == 64, (ratio, r.sizes)


def test_the_page_knows_the_logo_tone_and_the_brand_surfaces() -> None:
    from athena.renderers.compose import bind, logo_tone

    assert logo_tone(_logo("#2a1a10")) == "dark" and logo_tone(_logo("#fffaf3")) == "light"
    fam = families()["brand-panel"]
    page = bind(fam, "1:1", TEXT, BRAND, "data:,", None, logo_tone_="light").html
    assert 'class="r-1x1 logo-light primary-dark secondary-light background-light"' in page
    assert 'data-logo-on="primary"' in fam.template  # the family says what the logo sits on


def test_a_brand_colour_headline_falls_back_where_it_does_not_pass() -> None:
    from athena.renderers.compose import bind

    fam = families()["side-split"]  # asks for the headline in the brand colour on the background
    strong = bind(fam, "1:1", TEXT, BRAND, "data:,", None)
    assert "--fg-headline:#b5452b;" in strong.html
    pale = bind(fam, "1:1", TEXT, BrandTokens(primary="#f6e7a1", text="#2b2b2b"), "data:,", None)
    assert "--fg-headline:#2b2b2b;" in pale.html  # the pale brand colour fails on white: the text colour
    assert all(p["ratio"] >= 3.0 for p in pale.contrast_pairs if p["slot"] == "headline")


def test_a_translucent_card_is_checked_over_the_worst_photo() -> None:
    from athena.renderers.compose import bind

    fam = families()["corner-card"]  # a 92 % card: a black photo behind it darkens it a little
    pairs = {p["slot"]: p for p in bind(fam, "1:1", TEXT, BRAND, "data:,", None).contrast_pairs}
    assert pairs["subline"]["bg"] != BRAND.background and pairs["subline"]["ratio"] >= 4.5


def test_a_screenshot_chromium_could_not_capture_is_tried_again(monkeypatch: pytest.MonkeyPatch) -> None:
    """Headless Chromium sometimes answers "Unable to capture screenshot" before its first paint; the
    compositor waits for a frame and asks again instead of failing the picture."""
    from playwright.sync_api import Error as PlaywrightError
    from playwright.sync_api import Page

    real = Page.screenshot
    failures = {"left": 2}  # the first try in the first context, then its retry: a fresh context wins

    def flaky(self: Page, **kw: object) -> bytes:
        if failures["left"]:
            failures["left"] -= 1
            raise PlaywrightError("Protocol error (Page.captureScreenshot): Unable to capture screenshot")
        return real(self, **kw)  # type: ignore[arg-type]

    monkeypatch.setattr(Page, "screenshot", flaky)
    fam = families()["framed"]
    r = render(fam, fam.ratios[0], SHORT, BRAND, (_photo(), "image/jpeg"))
    assert r.png.startswith(b"\x89PNG") and failures["left"] == 0
