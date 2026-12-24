# ruff: noqa: F811
"""Reels from the frames of a campaign concept (ADR-0038): the same reel as a standalone post's, offered
after Gate 1 approved the post, from frames that finished QA, and packaged with the campaign's export."""

from __future__ import annotations

import csv
import io
import uuid
import zipfile
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from athena import reels
from athena.config import get_settings
from athena.db.engine import get_sessionmaker
from athena.db.tables import Artifact, AuditEvent, Upload, UsageEvent, WorkItem
from athena.metering.ledger import month_key, set_budget
from athena.storage import get_store
from athena.storage.blobs import blob_key
from athena.tools import video_gen
from athena.video_jobs import reconcile
from tests.test_clients import client  # noqa: F401  (fixture)
from tests.test_planning import (  # noqa: F401  (fixtures)
    ByPrompt,
    _briefed,
    confirm_alignment,
    planner,
)
from tests.test_production import _photo, _upload, inline  # noqa: F401  (fixture)
from tests.test_reels import _shots, _stop_shots, needs_ffmpeg, reeling  # noqa: F401  (fixture)


def _planned(client: TestClient, planner: ByPrompt, name: str) -> tuple[dict, str, list[str]]:  # type: ignore[type-arg]
    """A campaign planned to Gate 1: its URL and its post ids."""
    k, camp = _briefed(client, name)
    planner.photo_id = _upload(client, k["id"], _photo())
    url = f"/api/campaigns/{camp['id']}"
    client.post(f"{url}/plan", json={"start": "2026-12-01", "end": "2026-12-04"})
    confirm_alignment(client, camp["id"])
    plan = client.post(f"{url}/strategy-pick", json={"direction_index": 0}).json()["plan"]
    assert plan["state"] == "awaiting_gate_1"
    return k, url, [v["concept"]["id"] for v in plan["concepts"]]


def _approved(client: TestClient, planner: ByPrompt, name: str) -> tuple[dict, str, str, list[str]]:  # type: ignore[type-arg]
    """Gate 1 approved: the first post with two or more finished frames of one size."""
    k, url, ids = _planned(client, planner, name)
    r = client.post(f"{url}/gate1/approve")
    assert r.status_code == 200, r.text
    plan = r.json()["plan"]
    assert plan["state"] == "awaiting_gate_2"
    view = next(v for v in plan["concepts"] if len([i for i in v["items"] if i["state"] == "ready"]) >= 2)
    items = [i["id"] for i in view["items"] if i["language"] == "en"]
    assert len(items) >= 2
    return k, url, view["concept"]["id"], items[:2]


def _campaign_budget(k: dict, url: str, usd: float | None) -> None:  # type: ignore[type-arg]
    """The campaign's budget is the Gate 1 estimate plus 20 % (ADR-0044): a reel needs it raised."""
    with get_sessionmaker()() as s:
        set_budget(
            s,
            uuid.UUID(k["id"]),
            "campaign",
            url.rsplit("/", 1)[1],
            None if usd is None else round(usd * 1_000_000),
        )
        s.commit()


def _wait(url: str, cid: str, client: TestClient) -> dict:  # type: ignore[type-arg]
    from athena.api import routes_posts

    with get_sessionmaker()() as s:
        routes_posts.enqueue(reconcile(s))
    view = next(v for v in client.get(url).json()["plan"]["concepts"] if v["concept"]["id"] == cid)
    return view["reels"][0]


@needs_ffmpeg
def test_a_concept_with_finished_frames_makes_a_reel_that_is_exported(
    client: TestClient,  # noqa: F811
    planner: ByPrompt,  # noqa: F811
    inline: None,  # noqa: F811
    reeling: video_gen.FakeVideoProvider,  # noqa: F811
) -> None:
    reeling.checks_until_done = 2
    k, url, cid, items = _approved(client, planner, "Concept Reel Bakery")
    _campaign_budget(k, url, 100)
    reel_url = f"{url}/concepts/{cid}/reel"
    assert client.get("/api/reels").json()["available"] is True
    # Higgsfield prices every shot first; nothing is made by asking.
    price = client.post(f"{reel_url}/price", json={"shots": _shots(items)}).json()
    assert price["total_usd"] == 1.5 and [s["usd"] for s in price["shots"]] == [0.75, 0.75]
    assert price["priced_by"] == "Higgsfield" and reeling.requests == []
    r = client.post(reel_url, json={"shots": _shots(items), "transition": "cut"})
    assert r.status_code == 202, r.text
    reel = r.json()
    assert reel["state"] == "waiting" and reel["concept_id"] == cid and reel["url"] is None
    assert [s["state"] for s in reel["shots"]] == ["rendering"] * 2
    assert [s["step"] for s in reel["steps"]] == ["shot.0", "shot.1"]  # live steps; the join is still to come
    assert len(reeling.requests) == 2
    # The reel shows on the concept in the plan, and its shots are not clips of the pictures.
    view = next(v for v in client.get(url).json()["plan"]["concepts"] if v["concept"]["id"] == cid)
    assert [x["id"] for x in view["reels"]] == [reel["id"]]
    assert all(i["videos"] == [] for i in view["items"])
    assert _wait(url, cid, client)["state"] == "waiting"  # still rendering on the first look
    done = _wait(url, cid, client)
    assert done["state"] == "ready" and done["url"] and done["cost_usd"] == 1.5
    assert [s["step"] for s in done["steps"]] == ["shot.0", "shot.1", "reel.assemble"]
    with get_sessionmaker()() as s:
        usage = s.scalars(
            select(UsageEvent).where(
                UsageEvent.workspace_id == uuid.UUID(k["id"]), UsageEvent.provider == "higgsfield"
            )
        ).all()
        audit = s.scalars(select(AuditEvent).where(AuditEvent.action == "reel.make")).all()
    assert len(usage) == 2 and sum(u.cost_usd_micros for u in usage) == 1_500_000
    assert audit[-1].detail["concept"] == cid and audit[-1].detail["shots"] == 2
    # Gate 2, then the export: the reel is one video file beside the frames, and in the provenance sheet.
    for c in client.get(url).json()["plan"]["concepts"]:
        if c["gate1"] == "approve":
            client.post(f"{url}/concepts/{c['concept']['id']}/decision", json={"action": "approve"})
            client.post(
                f"{url}/concepts/{c['concept']['id']}/decision",
                json={"action": "approve", "stage": "client", "channel": "email"},
            )
    exported = client.post(f"{url}/export")
    assert exported.status_code == 202, exported.text
    run_id = exported.json()["plan"]["run_id"]
    with get_sessionmaker()() as s:
        pkg = s.scalars(
            select(Artifact).where(Artifact.kind == "ExportPackage", Artifact.run_id == uuid.UUID(run_id))
        ).one()
    archive = zipfile.ZipFile(
        io.BytesIO(get_store().get(blob_key(uuid.UUID(get_settings().tenant_id), pkg.body["blob_sha256"])))
    )
    videos = [n for n in archive.namelist() if n.endswith(".mp4")]
    assert len(videos) == 1 and videos[0].endswith("/video-1.mp4")
    assert archive.read(videos[0]) == get_store().get(
        blob_key(uuid.UUID(get_settings().tenant_id), _reel_blob(run_id))
    )
    prov = list(csv.DictReader(io.StringIO(archive.read("provenance.csv").decode())))
    [row] = [r for r in prov if r["file"] == videos[0]]
    assert row["kind"] == "video" and row["ai_made"] == "yes" and row["artifact_id"]
    assert "Multi-shot reel, 2 shots" in row["made_with"] and "reel" in row["picture_source"]
    assert {r["file"] for r in prov} == {n for n in archive.namelist() if n.endswith((".png", ".mp4"))}


def _reel_blob(run_id: str) -> str:
    with get_sessionmaker()() as s:
        asset = s.scalars(
            select(Artifact).where(Artifact.kind == "ReelAsset", Artifact.run_id == uuid.UUID(run_id))
        ).one()
        return str(asset.body["blob_sha256"])


def test_a_frame_that_is_not_finished_is_refused(
    client: TestClient,  # noqa: F811
    planner: ByPrompt,  # noqa: F811
    inline: None,  # noqa: F811
    reeling: video_gen.FakeVideoProvider,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(reels, "ffmpeg_available", lambda: True)
    _k, url, cid, items = _approved(client, planner, "Unfinished Concept Bakery")
    reel_url = f"{url}/concepts/{cid}/reel"
    with get_sessionmaker().begin() as s:  # the second frame stopped (or is still being made)
        s.get(WorkItem, uuid.UUID(items[1])).state = "needs_attention"  # type: ignore[union-attr]
    for path in ("/price", ""):
        r = client.post(reel_url + path, json={"shots": _shots(items)})
        assert r.status_code == 409 and "not finished" in r.json()["detail"]
    assert reeling.requests == []
    # A frame of another post, or one that does not exist, is not a shot of this post.
    other = client.post(reel_url, json={"shots": _shots([str(uuid.uuid4()), items[0]])})
    assert other.status_code == 404
    twice = client.post(reel_url, json={"shots": _shots([items[0], items[0]])})
    assert twice.status_code == 422 and "twice" in twice.json()["detail"]
    assert client.post(reel_url, json={"shots": _shots(items[:1])}).status_code == 422  # two to ten shots
    assert client.post(f"{url}/concepts/nope/reel", json={"shots": _shots(items)}).status_code == 404


def test_a_photo_of_people_needs_consent_before_it_is_made_into_a_reel(
    client: TestClient,  # noqa: F811
    planner: ByPrompt,  # noqa: F811
    inline: None,  # noqa: F811
    reeling: video_gen.FakeVideoProvider,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(reels, "ffmpeg_available", lambda: True)
    k, url, cid, items = _approved(client, planner, "Consent Concept Bakery")
    with get_sessionmaker().begin() as s:  # the photos show people and no consent is on record
        for up in s.scalars(select(Upload).where(Upload.workspace_id == uuid.UUID(k["id"]))):
            up.shows_people, up.people_consent = True, False
    refused = client.post(f"{url}/concepts/{cid}/reel", json={"shots": _shots(items)})
    assert refused.status_code == 409 and "consent" in refused.json()["detail"]
    assert reeling.requests == []


def test_the_budget_is_checked_for_the_whole_reel_first(
    client: TestClient,  # noqa: F811
    planner: ByPrompt,  # noqa: F811
    inline: None,  # noqa: F811
    reeling: video_gen.FakeVideoProvider,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(reels, "ffmpeg_available", lambda: True)
    k, url, cid, items = _approved(client, planner, "Budget Concept Bakery")
    reel_url = f"{url}/concepts/{cid}/reel"
    reeling.fail_estimate = True  # Higgsfield cannot price it: nothing is sent
    unpriced = client.post(reel_url, json={"shots": _shots(items)})
    assert unpriced.status_code == 424 and "Nothing was made" in unpriced.json()["detail"]
    reeling.fail_estimate = False
    # The campaign's own budget (the Gate 1 estimate plus 20 %) does not cover a reel until it is raised.
    capped = client.post(reel_url, json={"shots": _shots(items)})
    assert capped.status_code == 409 and "campaign's budget" in capped.json()["detail"]
    assert "Spend page" in capped.json()["detail"] and reeling.requests == []
    _campaign_budget(k, url, 100)
    with get_sessionmaker()() as s:
        set_budget(s, uuid.UUID(k["id"]), "workspace_month", month_key(datetime.now(UTC)), 1)
        s.commit()
    over = client.post(reel_url, json={"shots": _shots(items)})
    assert over.status_code == 409 and "No video was made" in over.json()["detail"]
    assert reeling.requests == []
    with get_sessionmaker()() as s:
        set_budget(s, uuid.UUID(k["id"]), "workspace_month", month_key(datetime.now(UTC)), None)
        s.commit()
    # No key, no reel; no ffmpeg, no reel.
    monkeypatch.delenv("ATHENA_HIGGSFIELD_API_KEY", raising=False)
    assert client.post(reel_url, json={"shots": _shots(items)}).status_code == 409
    monkeypatch.setenv("ATHENA_HIGGSFIELD_API_KEY", "kid:ksecret")
    monkeypatch.setattr(reels, "ffmpeg_available", lambda: False)
    nothing = client.post(reel_url, json={"shots": _shots(items)})
    assert nothing.status_code == 409 and "ffmpeg" in nothing.json()["detail"]
    assert reeling.requests == []


def test_a_reel_is_not_offered_before_gate_one_approves_the_post(
    client: TestClient,  # noqa: F811
    planner: ByPrompt,  # noqa: F811
    inline: None,  # noqa: F811
    reeling: video_gen.FakeVideoProvider,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(reels, "ffmpeg_available", lambda: True)
    _k, url, ids = _planned(client, planner, "Early Concept Bakery")
    shots = _shots([str(uuid.uuid4()), str(uuid.uuid4())])
    for path in ("/reel/price", "/reel"):
        r = client.post(f"{url}/concepts/{ids[0]}{path}", json={"shots": shots})
        assert r.status_code == 409 and "Gate 1" in r.json()["detail"]
    assert reeling.requests == []
    # A post the team rejected at Gate 1 never gets one either, once the gate is approved.
    client.post(f"{url}/concepts/{ids[1]}/decision", json={"action": "reject", "reasons": ["quality"]})
    assert client.post(f"{url}/gate1/approve").status_code == 200
    r = client.post(f"{url}/concepts/{ids[1]}/reel", json={"shots": shots})
    assert r.status_code == 409 and "Gate 1" in r.json()["detail"]


@needs_ffmpeg
def test_a_stopped_shot_of_a_concept_reel_is_made_again_and_the_reel_is_exported_once(
    client: TestClient,  # noqa: F811
    planner: ByPrompt,  # noqa: F811
    inline: None,  # noqa: F811
    reeling: video_gen.FakeVideoProvider,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reeling.checks_until_done = 2
    k, url, cid, items = _approved(client, planner, "Again Concept Bakery")
    _campaign_budget(k, url, 100)
    r = client.post(f"{url}/concepts/{cid}/reel", json={"shots": _shots(items), "transition": "cut"})
    assert r.status_code == 202, r.text
    _stop_shots(reeling, monkeypatch, {2})
    _wait(url, cid, client)
    reel = _wait(url, cid, client)
    assert reel["state"] == "needs_attention" and "shot 2" in reel["error"]
    assert [s["can_retry"] for s in reel["shots"]] == [False, True]
    retry = f"{url}/concepts/{cid}/reels/{reel['id']}/shots/1/retry"
    assert client.get(retry + "/price").json()["usd"] == 0.75
    assert client.post(f"{url}/concepts/nope/reels/{reel['id']}/shots/1/retry").status_code == 404
    assert client.post(f"{url}/concepts/{cid}/reels/{uuid.uuid4()}/shots/1/retry").status_code == 404
    assert client.post(retry).status_code == 202
    done = _wait(url, cid, client)
    assert done["state"] == "ready" and done["url"]
    for c in client.get(url).json()["plan"]["concepts"]:
        if c["gate1"] == "approve":
            client.post(f"{url}/concepts/{c['concept']['id']}/decision", json={"action": "approve"})
            client.post(
                f"{url}/concepts/{c['concept']['id']}/decision",
                json={"action": "approve", "stage": "client", "channel": "email"},
            )
    run_id = client.post(f"{url}/export").json()["plan"]["run_id"]
    with get_sessionmaker()() as s:
        pkg = s.scalars(
            select(Artifact).where(Artifact.kind == "ExportPackage", Artifact.run_id == uuid.UUID(run_id))
        ).one()
    assert [n for n in pkg.body["files"] if n.endswith(".mp4")] != []
    assert (
        len([n for n in pkg.body["files"] if n.endswith(".mp4")]) == 1
    )  # two versions of the request, one file


def test_the_plan_view_says_which_posts_are_suited_to_a_reel(
    client: TestClient,  # noqa: F811
    planner: ByPrompt,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ADR-0038: a post with several frames and a video placement is flagged, for advice only."""
    from athena.api import plan_view as pv

    _k, url, _ids = _planned(client, planner, "Suggested reel")
    concepts = client.get(url).json()["plan"]["concepts"]
    assert concepts and all(v["reel_suggested"] is False for v in concepts)  # feed placements only
    assert all(v["reel_source"] is None and v["concept"]["reel"] is False for v in concepts)

    # Make the feed a video placement: now only the posts with several frames are flagged.
    cfg = pv.scheduling_config().model_copy(update={"video_placements": {"instagram_feed": ["9:16"]}})
    monkeypatch.setattr(pv, "scheduling_config", lambda: cfg)
    plan = client.get(url).json()["plan"]
    flagged = {v["concept"]["id"] for v in plan["concepts"] if v["reel_suggested"]}
    multi = {
        v["concept"]["id"]
        for v in plan["concepts"]
        if len(v["concept"]["frames"]) >= 2 and v["concept"]["channel"] == "instagram_feed"
    }
    assert flagged == multi and flagged
    assert {v["reel_source"] for v in plan["concepts"] if v["reel_suggested"]} == {"rule"}
    assert any(not v["reel_suggested"] for v in plan["concepts"])  # single-frame posts are not
    assert plan["state"] == "awaiting_gate_1"  # nothing started by looking
