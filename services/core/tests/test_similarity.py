"""ADR-0060: a picture close to a competitor's is shown with a link at the gates, never blocked."""

from __future__ import annotations

import io

from PIL import Image, ImageDraw

from athena.competitors import close_pictures
from athena.schemas.brand import CompetitorPost, CompetitorPosts, CompetitorProfile
from athena.similarity import dhash, distance
from tests.test_clients import client  # noqa: F401  (fixture)


def _img(
    shift: int = 0, colour: tuple[int, int, int] = (200, 30, 30), size: tuple[int, int] = (400, 500)
) -> bytes:
    im = Image.new("RGB", size, (240, 240, 240))
    ImageDraw.Draw(im).ellipse((100 + shift, 150, 300 + shift, 350), fill=colour)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def _split() -> bytes:
    im = Image.new("RGB", (400, 500))
    ImageDraw.Draw(im).rectangle((0, 0, 200, 500), fill=(255, 255, 255))
    buf = io.BytesIO()
    im.save(buf, "JPEG")
    return buf.getvalue()


def test_fingerprints_tell_near_copies_from_different_pictures() -> None:
    big = io.BytesIO()
    Image.open(io.BytesIO(_img())).resize((800, 1000)).save(big, "JPEG", quality=80)
    a, near, resized, other = dhash(_img()), dhash(_img(6)), dhash(big.getvalue()), dhash(_split())
    assert a and near and resized and other
    assert distance(a, near) <= 10 and distance(a, resized) <= 4 and distance(a, other) > 20
    assert dhash(b"not a picture") is None


def test_close_pictures_name_the_competitor_post() -> None:
    posts = CompetitorPosts(
        checked_at="2026-11-08",
        competitors=[
            CompetitorProfile(
                name="Rival Eyewear",
                platform="instagram",
                handle="rival",
                url="https://www.instagram.com/rival/",
                read_ok=True,
                posts=[
                    CompetitorPost(
                        url="https://www.instagram.com/p/a1/", caption="New frames", image_hash=dhash(_img(4))
                    ),
                    CompetitorPost(
                        url="https://www.instagram.com/p/a2/", caption="Other", image_hash=dhash(_split())
                    ),
                    CompetitorPost(url="https://www.instagram.com/p/a3/", caption="No picture"),
                ],
            )
        ],
    )
    [m] = close_pictures([dhash(_img()) or ""], posts)
    assert (m.name, m.url, m.excerpt) == ("Rival Eyewear", "https://www.instagram.com/p/a1/", "New frames")
    assert m.score >= 0.84
    assert close_pictures([dhash(_img(0, (20, 20, 200), (300, 300))) or ""], posts, limit=2) is not None
    assert close_pictures([], posts) == [] and close_pictures(["0" * 16], None) == []


def test_a_competitor_picture_becomes_a_style_reference(client, monkeypatch) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    """ADR-0060: staff keep a competitor's picture as a style reference; it is marked as such and
    never offered as the client's own photo. An expired link says how to fix it."""
    import uuid

    from athena.artifacts import NewArtifact, write_artifact
    from athena.db.engine import get_sessionmaker
    from athena.db.tables import Workspace
    from athena.steps import social
    from tests.test_clients import _new

    k = _new(client, "Reference Eyewear")
    posts = CompetitorPosts(
        checked_at="2026-11-08",
        competitors=[
            CompetitorProfile(
                name="Rival Eyewear",
                platform="instagram",
                handle="rival",
                url="https://www.instagram.com/rival/",
                read_ok=True,
                posts=[
                    CompetitorPost(
                        url="https://www.instagram.com/p/a1/", image_url="https://cdn.example.test/a1.jpg"
                    )
                ],
            )
        ],
    )
    with get_sessionmaker().begin() as s:
        ws = s.get(Workspace, uuid.UUID(k["id"]))
        assert ws is not None
        write_artifact(
            s,
            NewArtifact(kind="CompetitorPosts", body=posts.model_dump(mode="json")),
            tenant_id=ws.tenant_id,
            producer="t",
            workspace_id=ws.id,
        )
    monkeypatch.setattr(social, "_download", lambda url: (_img(), "image/png"))
    r = client.post(
        f"/api/clients/{k['id']}/competitors/reference", json={"post_url": "https://www.instagram.com/p/a1/"}
    )
    assert r.status_code == 201, r.text
    f = r.json()
    assert f["purpose"] == "brand" and f["kind"] == "image" and "competitor reference" in f["tags"]
    assert f["filename"] == "Rival Eyewear reference.png" and not f["rights_attested"]
    assert f["source_url"] == "https://www.instagram.com/p/a1/"

    monkeypatch.setattr(social, "_download", lambda url: None)
    gone = client.post(
        f"/api/clients/{k['id']}/competitors/reference", json={"post_url": "https://www.instagram.com/p/a1/"}
    )
    assert gone.status_code == 409 and "expired" in gone.text
    nope = client.post(
        f"/api/clients/{k['id']}/competitors/reference", json={"post_url": "https://www.instagram.com/p/zz/"}
    )
    assert nope.status_code == 404


def test_the_scene_brief_names_style_references_apart_from_product_photos() -> None:
    from athena.renderers.compose import families
    from athena.schemas.production import PostRequest, TextLayers
    from athena.steps.production import compile_context

    family = next(iter(families().values()))
    req = PostRequest.model_validate(
        {
            "work_item_id": "w1",
            "ratio": "4:5",
            "family": family.name,
            "source": "generate",
            "idea": "Glasses on a desk at dawn",
            "text": TextLayers(headline="See more").model_dump(),
            "product_file_ids": ["a", "b"],
        }
    )
    text = compile_context(req, family, None, None, styles=1)
    assert "1 photo(s) of the product" in text and "1 picture(s) are attached as a style reference" in text
