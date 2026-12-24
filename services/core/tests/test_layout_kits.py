"""Layout kits (ADR-0040): the client's families, defaults, signature and variety."""

from __future__ import annotations

from types import SimpleNamespace

from fastapi.testclient import TestClient

from athena.layout_kits import allowed, default_family, spread
from athena.renderers.compose import families
from athena.schemas.brand import LayoutKit
from tests.test_clients import _new, client  # noqa: F401  (fixture)
from tests.test_production import inline  # noqa: F401  (fixture)


def _c(fam: str, channel: str = "instagram_feed", day: str = "2026-12-01") -> SimpleNamespace:
    return SimpleNamespace(template_family=fam, channel=channel, date=day, ratios=["4:5"], notes=[])


def test_kits_choose_families_and_defaults() -> None:
    names = list(families())
    kit = LayoutKit(excluded=[n for n in names if n != "polaroid"])
    assert list(allowed(kit)) == ["polaroid"]
    assert list(allowed(LayoutKit(excluded=names))) == names  # excluding everything falls back
    kit = LayoutKit(defaults={"carousel": "side-split"})
    assert default_family(kit, "carousel", allowed(kit)) == "side-split"
    assert default_family(kit, "single_image", allowed(kit)) == "bottom-scrim"


def test_no_family_takes_more_than_forty_percent_of_a_channels_month() -> None:
    posts = [_c("bottom-scrim") for _ in range(5)] + [_c("bottom-scrim", channel="facebook_feed")]
    out = spread(posts, LayoutKit())
    ig = [p.template_family for p in out if p.channel == "instagram_feed"]
    assert ig.count("bottom-scrim") == 2 and len(set(ig)) >= 3
    assert any("40%" in n for p in out for n in p.notes)
    assert out[-1].template_family == "bottom-scrim" and out[-1].notes == []  # its own channel: one post
    signature = spread([_c("polaroid") for _ in range(5)], LayoutKit(signature="polaroid"))
    assert all(p.template_family == "polaroid" for p in signature)  # the signature may repeat


def test_a_client_saves_its_kit_and_sees_only_its_families(client: TestClient) -> None:  # noqa: F811
    k = _new(client, "Kit Bakery")
    url = f"/api/clients/{k['id']}/layout-kit"
    first = client.get(url).json()
    assert first["version"] is None and len(first["families"]) == len(families())
    assert client.put(url, json={"excluded": ["nope"]}).status_code == 422
    assert (
        client.put(url, json={"excluded": ["polaroid"], "defaults": {"carousel": "polaroid"}}).status_code
        == 422
    )
    r = client.put(
        url,
        json={
            "excluded": ["polaroid", "top-band"],
            "defaults": {"carousel": "side-split"},
            "signature": "brand-panel",
        },
    )
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["version"] == 1 and v["kit"]["signature"] == "brand-panel"
    assert {f["name"] for f in v["families"] if f["excluded"]} == {"polaroid", "top-band"}
    names = [f["name"] for f in client.get("/api/layouts", params={"client_id": k["id"]}).json()]
    assert "polaroid" not in names and "brand-panel" in names
    assert len(client.get("/api/layouts").json()) == len(families())  # the base library is unchanged
    assert client.put(url, json={"excluded": []}).json()["version"] == 2  # a new version each save


def test_each_template_previews_with_the_clients_brand(client: TestClient) -> None:  # noqa: F811
    """ADR-0040: a live preview per template and ratio, rendered free on a neutral plate, cached."""
    import io

    from PIL import Image

    from athena.api import routes_kits

    k = _new(client, "Preview Bakery")
    url = f"/api/clients/{k['id']}/layout-kit/preview"
    r = client.get(f"{url}/bottom-scrim", params={"ratio": "4:5"})
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert Image.open(io.BytesIO(r.content)).size == (1080, 1350)
    cached = len(routes_kits._PREVIEWS)  # pyright: ignore[reportPrivateUsage]
    assert client.get(f"{url}/bottom-scrim", params={"ratio": "4:5"}).content == r.content
    assert len(routes_kits._PREVIEWS) == cached  # pyright: ignore[reportPrivateUsage]  # served from cache
    assert client.get(f"{url}/no-such-template").status_code == 404
    assert client.get(f"{url}/bottom-scrim", params={"ratio": "3:1"}).status_code == 422


def test_override_css_may_only_restyle() -> None:
    from athena.layout_kits import check_css

    assert check_css(".headline { letter-spacing: .02em; text-transform: uppercase; }") is None
    assert check_css(".badge { background: url(data:image/png;base64,AAAA) }") is None
    assert "not allowed" in (check_css("@import 'https://evil.example/x.css';") or "")
    assert "data:image" in (check_css(".a { background: url(https://example.com/x.png) }") or "")
    assert "not allowed" in (check_css("</style><script>alert(1)</script>") or "")
    assert "braces" in (check_css(".a { color: red") or "")
    assert "4,000" in (check_css("a{}" * 2000) or "")


def test_a_kit_override_is_previewed_saved_and_pinned_into_new_posts(
    client: TestClient,  # noqa: F811
    inline: None,  # noqa: F811
) -> None:
    """ADR-0040: the designer's CSS for a family shows in the preview, and new posts carry it."""
    from sqlalchemy import select

    from athena.db.engine import get_sessionmaker
    from athena.db.tables import Artifact
    from tests.test_production import TEXT, _photo, _upload

    k = _new(client, "Fork Bakery")
    kit_url = f"/api/clients/{k['id']}/layout-kit"
    css = "[data-slot=headline] { text-transform: uppercase; } .scrim { opacity: .5 }"
    plain = client.get(f"{kit_url}/preview/bottom-scrim").content
    tried = client.get(f"{kit_url}/preview/bottom-scrim", params={"css": css})
    assert tried.status_code == 200 and tried.content != plain  # the unsaved CSS changes the picture
    assert client.get(f"{kit_url}/preview/bottom-scrim", params={"css": "@import 'x'"}).status_code == 422
    bad = client.put(kit_url, json={"overrides": {"bottom-scrim": "@import 'https://x.example/a.css';"}})
    assert bad.status_code == 422 and "not allowed" in bad.json()["detail"]
    assert client.put(kit_url, json={"overrides": {"nope": "a{}"}}).status_code == 422
    r = client.put(kit_url, json={"overrides": {"bottom-scrim": f"  {css}  "}})
    assert r.status_code == 200 and r.json()["kit"]["overrides"] == {"bottom-scrim": css}
    assert client.get(f"{kit_url}/preview/bottom-scrim").content == tried.content  # saved = previewed

    fid = _upload(client, k["id"], _photo())
    post = client.post(
        f"/api/clients/{k['id']}/posts",
        json={"file_id": fid, "ratios": ["4:5"], "family": "bottom-scrim", "text": TEXT.model_dump()},
    )
    assert post.status_code == 202, post.text
    with get_sessionmaker()() as s:
        specs = s.scalars(
            select(Artifact).where(Artifact.workspace_id == k["id"], Artifact.kind == "PromptSpec")
        ).all()
    assert specs and all(a.body["layout_css"] == css for a in specs)
