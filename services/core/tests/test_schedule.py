"""Scheduling (ADR-0043): ScheduledPost states, the schedule view and scheduler import files."""

from __future__ import annotations

import csv
import io
import uuid
from datetime import datetime, timedelta

from fastapi.testclient import TestClient

from athena.artifacts import NewArtifact, write_artifact
from athena.db.engine import get_sessionmaker
from athena.db.tables import Campaign
from athena.publishers.scheduler_csv import (
    buffer_csv,
    csv_formats,
    hootsuite_csv,
    hootsuite_media,
    metricool_csv,
    videos_left_out,
)
from athena.scheduling import can_move, default_time, now_local, scheduling_config
from athena.schemas.publishing import ScheduledImage, ScheduledPost, ScheduledVideo
from tests.test_clients import _new, client  # noqa: F401  (fixture)


def _post(**over: object) -> ScheduledPost:
    body: dict[str, object] = {
        "campaign_id": "c1",
        "concept_id": "k1",
        "placement": "instagram_feed",
        "channel": "instagram",
        "scheduled_at": default_time("instagram_feed", "2026-12-01"),
        "format": "carousel",
        "hook": "Three Crombolonis, one Kouign Amann on us",
        "caption": "Buy 3 Crombolonis and the Kouign Amann is on us. While stocks last.",
        "hashtags": ["#tiongbahru", "#croissant"],
        "alt_text": "Three filled croissant rolls on a peach background.",
        "images": [
            ScheduledImage(blob_sha256="b" * 64, ratio="4:5", frame_index=1, work_item_id="w2"),
            ScheduledImage(blob_sha256="a" * 64, ratio="4:5", frame_index=0, work_item_id="w1"),
        ],
    }
    body.update(over)
    return ScheduledPost.model_validate(body)


def _url(sha: str) -> str:
    return f"https://files.example/{sha[:4]}.png"


def test_default_times_are_singapore_time() -> None:
    at = default_time("instagram_feed", "2026-12-01")
    assert at.isoformat() == "2026-12-01T19:30:00+08:00"
    assert default_time("something_new", "2026-12-01").hour == 12  # the fallback
    assert scheduling_config().link_days <= 7  # a presigned link lasts at most 7 days


def test_buffer_file_matches_its_template() -> None:
    rows = list(csv.reader(io.StringIO(buffer_csv([_post()], _url))))
    assert rows[0] == ["Text", "Image URL", "Tags", "Posting Time"]
    text, image, tags, when = rows[1]
    assert text.endswith("While stocks last.\n\n#tiongbahru #croissant")
    assert image == "https://files.example/aaaa.png"  # frame 1: Buffer takes single images only
    assert tags == "" and when == "2026-12-01 19:30"


def test_metricool_file_matches_its_field_list() -> None:
    fmt = csv_formats().formats["metricool"]
    story = _post(placement="facebook_story", channel="facebook")
    rows = list(csv.DictReader(io.StringIO(metricool_csv([_post(), story], _url))))
    assert list(rows[0].keys()) == fmt.columns and fmt.checked == "2026-11-07"
    ig, fb, fb_next = rows  # ADR-0038: a two-frame story is two stories, a minute apart
    assert fb_next["Time"] == "19:31:00" and fb_next["Picture Url 1"].endswith("bbbb.png")
    assert fb["Picture Url 1"].endswith("aaaa.png") and fb["Picture Url 2"] == ""
    assert (ig["Date"], ig["Time"], ig["Draft"]) == ("2026-12-01", "19:30:00", "FALSE")
    assert ig["Instagram"] == "TRUE" and ig["Facebook"] == "FALSE" and ig["Instagram Post Type"] == "POST"
    assert ig["Picture Url 1"].endswith("aaaa.png") and ig["Picture Url 2"].endswith("bbbb.png")
    assert ig["Alt text picture 1"].startswith("Three filled")
    assert (
        fb["Facebook"] == "TRUE" and fb["Facebook Post Type"] == "STORY" and fb["Instagram Post Type"] == ""
    )


def test_hootsuite_file_matches_its_documented_columns() -> None:
    fmt = csv_formats().formats["hootsuite"]
    rows = list(csv.reader(io.StringIO(hootsuite_csv([_post()], _url))))
    assert rows[0] == fmt.columns == ["Date", "Message", "Link"] and fmt.checked == "2026-12-26"
    when, text, link = rows[1]
    assert when == "2026/12/01 19:30" and len(rows) == 2
    assert text.endswith("While stocks last.\n\n#tiongbahru #croissant")
    assert link == ""  # a picture link there would be published with the post


def test_hootsuite_times_are_five_minute_slots_with_one_post_each() -> None:
    at = default_time("instagram_feed", "2026-12-01")
    posts = [_post(scheduled_at=at + timedelta(minutes=m)) for m in (0, 0, 2, 58)]
    rows = list(csv.reader(io.StringIO(hootsuite_csv(posts, _url))))[1:]
    assert [r[0][-5:] for r in rows] == ["19:30", "19:35", "19:40", "20:30"]


def test_hootsuite_leaves_stories_out_and_the_note_lists_media_and_what_is_missing() -> None:
    story = _post(placement="instagram_story", format="story_sequence", hook="Story hook")
    posts = [_post(), story, _video_post(scheduled_at=default_time("instagram_feed", "2026-12-02"))]
    assert len(list(csv.reader(io.StringIO(hootsuite_csv(posts, _url))))) == 3  # header, feed, reel
    in_file, left_out = hootsuite_media(posts, _url).split("Not in the Hootsuite file")
    assert in_file.index("aaaa.png") < in_file.index("bbbb.png") < in_file.index("cccc.png")
    assert "Story hook" in left_out and "Story hook" not in in_file


def test_state_moves() -> None:
    assert can_move("ready", "scheduled") and can_move("scheduled", "published")
    assert can_move("needs_republish", "scheduled") and can_move("cancelled", "ready")
    assert not can_move("published", "ready") and not can_move("ready", "failed")


def _seed(client_id: str, posts: list[ScheduledPost]) -> tuple[str, list[str]]:
    with get_sessionmaker().begin() as s:
        camp = Campaign(
            workspace_id=uuid.UUID(client_id), name="Croissant offer", status="briefed", created_by="t"
        )
        s.add(camp)
        s.flush()
        ids = []
        for p in posts:
            p.campaign_id = str(camp.id)
            aid = write_artifact(
                s,
                NewArtifact(kind="ScheduledPost", body=p.model_dump(mode="json")),
                tenant_id=_tenant(s, camp),
                producer="step:export.package",
                workspace_id=camp.workspace_id,
            )
            ids.append(aid)
        from athena.db.tables import Artifact

        lineages = [str(s.get_one(Artifact, i).lineage_id) for i in ids]
        return str(camp.id), lineages


def _tenant(s, camp: Campaign) -> uuid.UUID:  # type: ignore[no-untyped-def]
    from athena.db.tables import Workspace

    return s.get_one(Workspace, camp.workspace_id).tenant_id


def test_the_schedule_moves_posts_by_hand_and_offers_fresh_import_files(client: TestClient) -> None:  # noqa: F811
    k = _new(client, "Schedule Bakery")
    now = now_local().replace(second=0, microsecond=0)
    camp, (late, later, fb) = _seed(
        k["id"],
        [
            _post(scheduled_at=now - timedelta(hours=2)),
            _post(concept_id="k2", scheduled_at=now + timedelta(days=3)),
            _post(
                concept_id="k2",
                placement="facebook_feed",
                channel="facebook",
                scheduled_at=now + timedelta(days=3),
            ),
        ],
    )
    view = client.get("/api/schedule", params={"client_id": k["id"]}).json()
    # Same time: by placement, so facebook_feed comes before instagram_feed whatever order Postgres returns.
    assert [p["id"] for p in view["posts"]] == [late, fb, later] and view["overdue"] == 1
    first = view["posts"][0]
    assert first["overdue"] and first["campaign_name"] == "Croissant offer" and first["frames"] == 2
    assert first["client_name"] == "Schedule Bakery" and first["thumb_url"]
    if now.date() == (now - timedelta(hours=2)).date():
        assert view["publishing_today"] == [late]

    # By hand: scheduled elsewhere, then published with its link. Each change is a new version.
    url = f"/api/scheduled-posts/{late}/state"
    assert client.post(url, json={"state": "failed"}).status_code == 409  # not handed over yet
    r = client.post(url, json={"state": "scheduled", "note": "Queued in Metricool"})
    assert r.status_code == 200 and r.json()["state"] == "scheduled" and r.json()["version"] == 2
    bad = client.post(url, json={"state": "published", "external_ref": "instagram.com/p/x"})
    assert bad.status_code == 422
    r = client.post(url, json={"state": "published", "external_ref": "https://www.instagram.com/p/abc/"})
    done = r.json()
    assert done["state"] == "published" and done["external_ref"].endswith("/abc/") and not done["overdue"]
    assert client.post(url, json={"state": "ready"}).status_code == 409  # published is final
    assert client.post("/api/scheduled-posts/nope/state", json={"state": "ready"}).status_code == 404

    # Import files are generated on download, from the posts still to schedule.
    m = client.get(f"/api/campaigns/{camp}/schedule.csv", params={"format": "metricool"})
    assert m.status_code == 200 and m.headers["content-type"].startswith("text/csv")
    assert m.headers["x-format-checked"] == "2026-11-07" and "metricool-" in m.headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(m.text)))
    assert len(rows) == 2  # the published post is not offered again
    assert client.get(f"/api/campaigns/{camp}/schedule.csv", params={"format": "buffer"}).status_code == 422
    b = client.get(f"/api/campaigns/{camp}/schedule.csv", params={"format": "buffer", "channel": "facebook"})
    assert b.status_code == 200 and len(list(csv.reader(io.StringIO(b.text)))) == 2
    h = client.get(f"/api/campaigns/{camp}/schedule.csv", params={"format": "hootsuite"})
    assert h.status_code == 422 and "Hootsuite" in h.json()["detail"]
    assert client.get(f"/api/campaigns/{uuid.uuid4()}/schedule.csv").status_code == 404
    assert isinstance(datetime.fromisoformat(view["posts"][1]["scheduled_at"]), datetime)


def test_a_story_sequence_is_one_buffer_row_per_frame_in_order() -> None:
    story = _post(placement="instagram_story", format="story_sequence")
    rows = list(csv.reader(io.StringIO(buffer_csv([story], _url))))[1:]
    assert [(r[1][-8:], r[3]) for r in rows] == [
        ("aaaa.png", "2026-12-01 19:30"),
        ("bbbb.png", "2026-12-01 19:31"),
    ]


def _video_post(**over: object) -> ScheduledPost:
    video = ScheduledVideo(
        blob_sha256="c" * 64, ratio="9:16", duration=12.0, work_item_id="v1", keyframe_sha256="d" * 64
    )
    fields: dict[str, object] = {
        "placement": "instagram_reel",
        "format": "reel",
        "images": [],
        "video": video,
    }
    return _post(**(fields | over))


def test_buffer_leaves_a_video_post_out_and_the_note_lists_it() -> None:
    """Buffer's file has no video column and a link in the text would reach the published caption."""
    rows = list(csv.reader(io.StringIO(buffer_csv([_video_post()], _url))))
    assert rows == [["Text", "Image URL", "Tags", "Posting Time"]]  # header only
    note = videos_left_out([_video_post()], _url)
    assert "https://files.example/cccc.png" in note and "not in the Buffer files" in note
    assert videos_left_out([], _url) == ""


def test_metricool_video_post_puts_the_link_in_the_media_column_without_splitting() -> None:
    fmt = csv_formats().formats["metricool"]
    story = _video_post(placement="facebook_story", channel="facebook")
    rows = list(csv.DictReader(io.StringIO(metricool_csv([_video_post(), story], _url))))
    assert list(rows[0].keys()) == fmt.columns and len(rows) == 2  # a video story is one row
    assert rows[0]["Picture Url 1"].endswith("cccc.png") and rows[0]["Picture Url 2"] == ""
    assert rows[0]["Instagram"] == "TRUE" and rows[1]["Facebook Post Type"] == "STORY"
    assert fmt.video_column == "Picture Url 1" and fmt.video_checked
