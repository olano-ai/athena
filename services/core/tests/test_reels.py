# ruff: noqa: F811
"""Multi-shot reels (ADR-0038): shots are clips, a waiting reel joins them, nothing is made unpriced."""

from __future__ import annotations

import shutil
import subprocess
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from athena import reels
from athena.api import routes_posts, routes_reels, routes_video, routes_video_hooks
from athena.config import get_settings
from athena.db.engine import get_sessionmaker
from athena.db.tables import Artifact, Upload, UsageEvent
from athena.llm.providers import FakeProvider
from athena.metering.ledger import month_key, set_budget
from athena.orchestration.definitions import get_machine
from athena.schemas.production import QACheck
from athena.steps import reel as _reel_steps  # noqa: F401  (registers reel.assemble)
from athena.steps import video as _video_steps  # noqa: F401  (registers video.submit and video.store)
from athena.tools import video_gen
from athena.video_jobs import reconcile
from tests.test_clients import _new, client  # noqa: F401  (fixture)
from tests.test_generation import critic, generation  # noqa: F401  (fixture)
from tests.test_production import TEXT, _photo, _upload

needs_ffmpeg = pytest.mark.skipif(not reels.ffmpeg_available(), reason="ffmpeg is not installed")


def make_clip(path: Path, seconds: float = 2.0, colour: str = "red", size: str = "270x480") -> bytes:
    subprocess.run(  # noqa: S603
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"color=c={colour}:s={size}:d={seconds}:r=24",
            "-pix_fmt",
            "yuv420p",
            str(path),
        ],
        check=True,
    )
    return path.read_bytes()


# --- the machine, the graph and the checks -----------------------------------------------------


def test_the_reel_waits_for_its_shots_then_assembles() -> None:
    m = get_machine("work_item.reel")
    assert m.next("created", "wait").to == "waiting"
    t = m.next("waiting", "start")
    assert t.to == "assembling" and t.enqueue == ("reel.assemble",)
    assert m.next("assembling", "reel_ready").to == "ready"
    assert m.next("assembling", "step_failed").to == "needs_attention"


def test_filter_graph_cuts_or_cross_fades_every_shot_to_one_size() -> None:
    size = reels.target_size("9:16")
    assert size == (720, 1280)
    cut = reels.filter_graph([2.0, 3.0, 2.5], "cut", size)
    assert "concat=n=3:v=1:a=0[out]" in cut and cut.count("scale=720:1280") == 3
    fade = reels.filter_graph([2.0, 3.0, 2.5], "fade", size)
    d = reels.reel_config().transition_seconds
    assert f"[v0][v1]xfade=transition=fade:duration={d}:offset={2.0 - d:.3f}[x1]" in fade
    assert f"[x1][v2]xfade=transition=fade:duration={d}:offset={2.0 + 3.0 - 2 * d:.3f}[out]" in fade


def test_the_length_and_the_cuts_are_checked_as_advice() -> None:
    assert reels.reel_seconds([3.0, 3.0], "cut") == 6.0
    assert reels.reel_seconds([3.0, 3.0], "fade") == pytest.approx(
        6.0 - reels.reel_config().transition_seconds
    )
    ok = reels.checks_for([5.0, 5.0], [0.1], "cut")
    assert all(c.passed and c.advisory for c in ok)
    long = reels.checks_for([40.0, 40.0], [0.9], "cut")
    by = {c.name: c for c in long}
    assert not by["reel_length"].passed and "60-second slot" in by["reel_length"].detail
    assert not by["cut_jumps"].passed and "shot 1 and shot 2" in by["cut_jumps"].detail
    assert all(c.advisory for c in long)  # advice: a person looks at the reel at the gate
    assert reels.cut_jump(bytes([0] * 256), bytes([255] * 256)) == 1.0
    assert isinstance(long[0], QACheck)


@needs_ffmpeg
def test_assemble_joins_real_clips_into_one_silent_reel(tmp_path: Path) -> None:
    clips = [
        make_clip(tmp_path / f"{i}.mp4", 2.0, colour) for i, colour in enumerate(("red", "blue", "green"))
    ]
    out = reels.assemble(clips, ratio="9:16", transition="fade")
    d = reels.reel_config().transition_seconds
    assert out.seconds == pytest.approx(6.0 - 2 * d, abs=0.3)
    path = tmp_path / "reel.mp4"
    path.write_bytes(out.data)
    probe = subprocess.run(  # noqa: S603
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "stream=codec_type,width,height",
            "-of",
            "csv=p=0",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    assert probe == ["video,720,1280"]  # one video stream, no audio, the reel's size
    assert {c.name for c in out.checks} == {"reel_length", "cut_jumps"}
    with pytest.raises(reels.ReelError, match="at least two"):
        reels.assemble(clips[:1], ratio="9:16", transition="cut")
    with pytest.raises(reels.ReelError, match="not a playable video"):
        reels.assemble([clips[0], b"junk"], ratio="9:16", transition="cut")


# --- through the API ---------------------------------------------------------------------------


@pytest.fixture
def reeling(
    monkeypatch: pytest.MonkeyPatch,
    client: TestClient,  # noqa: F811
    tmp_path: Path,
) -> video_gen.FakeVideoProvider:
    for mod in (routes_video, routes_video_hooks, routes_reels):
        monkeypatch.setattr(mod, "enqueue", routes_posts.enqueue)
    monkeypatch.setenv("ATHENA_HIGGSFIELD_API_KEY", "kid:ksecret")
    get_settings.cache_clear()
    fake = video_gen.FakeVideoProvider()
    if reels.ffmpeg_available():
        fake.clip = make_clip(tmp_path / "shot.mp4", 2.0)
    monkeypatch.setitem(video_gen.VIDEO_PROVIDERS, "higgsfield", fake)
    return fake


def _carousel(  # noqa: F811
    client: TestClient, generation: dict, name: str, frames: int = 3
) -> tuple[dict, str, list[str]]:  # type: ignore[type-arg]
    k = _new(client, name)
    llm: FakeProvider = generation["llm"]  # type: ignore[assignment]
    llm.replies = [critic()] * frames
    fids = [_upload(client, k["id"], _photo()) for _ in range(frames)]
    post = client.post(
        f"/api/clients/{k['id']}/posts",
        json={
            "ratios": ["4:5"],
            "family": "bottom-scrim",
            "text": TEXT.model_dump(),
            "frames": [
                {
                    "source": "photo",
                    "file_id": fid,
                    "text": {**TEXT.model_dump(), "headline": f"Frame {n + 1}"},
                }
                for n, fid in enumerate(fids)
            ],
        },
    )
    assert post.status_code == 202, post.text
    pid = post.json()["id"]
    items = sorted(client.get(f"/api/posts/{pid}").json()["items"], key=lambda i: i["frame_index"])
    assert [i["state"] for i in items] == ["ready"] * frames
    return k, pid, [i["id"] for i in items]


def _shots(items: list[str]) -> list[dict]:  # type: ignore[type-arg]
    return [
        {"item_id": i, "motion": f"Slow push in on frame {n + 1}", "duration": 5} for n, i in enumerate(items)
    ]


def _wait_done(post: str, client: TestClient) -> dict:  # type: ignore[type-arg]  # noqa: F811
    """What the minute-by-minute reconciler does, once: look at every rendering shot."""
    with get_sessionmaker()() as s:
        routes_posts.enqueue(reconcile(s))
    return client.get(f"/api/posts/{post}").json()["reels"][0]


@needs_ffmpeg
def test_frames_of_a_post_become_shots_and_one_metered_reel(
    client: TestClient,  # noqa: F811
    generation: dict,  # type: ignore[type-arg]  # noqa: F811
    reeling: video_gen.FakeVideoProvider,
) -> None:
    reeling.checks_until_done = 2
    k, post, items = _carousel(client, generation, "Reel Bakery")
    assert client.get("/api/reels").json()["available"] is True
    # Higgsfield prices every shot before anything is made; joining is free.
    price = client.post(f"/api/posts/{post}/reel/price", json={"shots": _shots(items)}).json()
    assert price["total_usd"] == 2.25 and [s["usd"] for s in price["shots"]] == [0.75] * 3
    assert price["priced_by"] == "Higgsfield" and reeling.requests == []
    r = client.post(f"/api/posts/{post}/reel", json={"shots": _shots(items), "transition": "fade"})
    assert r.status_code == 202, r.text
    reel = r.json()
    assert reel["state"] == "waiting", reel
    assert [s["state"] for s in reel["shots"]] == ["rendering"] * 3, [s["error"] for s in reel["shots"]]
    assert reel["url"] is None
    assert [s["step"] for s in reel["steps"]] == ["shot.0", "shot.1", "shot.2"]  # the join is still to come
    assert len(reeling.requests) == 3
    # The shots are not clips of their pictures.
    assert all(i["videos"] == [] for i in client.get(f"/api/posts/{post}").json()["items"])
    first = _wait_done(post, client)  # still rendering on the first look (checks_until_done)
    assert first["state"] == "waiting"
    done = _wait_done(post, client)
    assert done["state"] == "ready" and done["url"] and done["shots"][0]["state"] == "ready"
    assert done["duration"] == pytest.approx(6.0 - 2 * reels.reel_config().transition_seconds, abs=0.4)
    assert done["cost_usd"] == 2.25 and {c["name"] for c in done["checks"]} == {"reel_length", "cut_jumps"}
    assert [s["step"] for s in done["steps"]] == ["shot.0", "shot.1", "shot.2", "reel.assemble"]
    assert all(s["status"] == "succeeded" for s in done["steps"])
    with get_sessionmaker()() as s:
        usage = s.scalars(
            select(UsageEvent).where(
                UsageEvent.workspace_id == uuid.UUID(k["id"]), UsageEvent.provider == "higgsfield"
            )
        ).all()
    assert len(usage) == 3 and sum(u.cost_usd_micros for u in usage) == 2_250_000  # the shots, once each


@needs_ffmpeg
def test_a_reel_is_marked_out_of_date_when_a_frame_changes_and_is_not_remade(
    client: TestClient,  # noqa: F811
    generation: dict,  # type: ignore[type-arg]  # noqa: F811
    reeling: video_gen.FakeVideoProvider,
) -> None:
    """ADR-0038 with ADR-0063: a frame changed after its shot was made marks the reel, nothing reruns."""
    from athena.impact import latest_for_item

    _k, post, items = _carousel(client, generation, "Changing Reel Bakery")
    r = client.post(f"/api/posts/{post}/reel", json={"shots": _shots(items), "transition": "cut"})
    assert r.status_code == 202, r.text
    assert r.json()["out_of_date"] == []
    done = _wait_done(post, client)
    assert done["state"] == "ready" and done["out_of_date"] == []
    asked = len(reeling.requests)
    # Frame 2 gets a new finished picture (as a regenerate, an edit or a re-layout would make).
    from athena.artifacts import NewArtifact, write_artifact
    from athena.db.tables import Provenance

    with get_sessionmaker().begin() as s:
        art = latest_for_item(s, uuid.UUID(items[1]), "Asset")
        assert art is not None
        made_by = s.scalars(select(Provenance).where(Provenance.artifact_id == art.artifact_id)).one()
        write_artifact(
            s,
            NewArtifact(kind="Asset", body={**art.body, "blob_sha256": "0" * 64}, lineage_id=art.lineage_id),
            tenant_id=art.tenant_id,
            producer="test",
            workspace_id=art.workspace_id,
            run_id=art.run_id,
            step=made_by.step,
            step_run_id=made_by.step_run_id,
            attempt=made_by.attempt + 1,
        )
    reel = client.get(f"/api/posts/{post}").json()["reels"][0]
    assert reel["state"] == "ready" and reel["url"]  # the reel made from the old frame is kept
    assert reel["out_of_date"] == ["Shot 2: its frame has changed since the shot was made."]
    assert [s["out_of_date"] for s in reel["shots"]] == [False, True, False]
    assert len(reeling.requests) == asked  # nothing was sent to Higgsfield again


@needs_ffmpeg
def test_a_reel_can_end_on_its_last_frame_held_still(
    client: TestClient,  # noqa: F811
    generation: dict,  # type: ignore[type-arg]  # noqa: F811
    reeling: video_gen.FakeVideoProvider,
) -> None:
    """ADR-0038: the end card is the last frame's finished picture (composited, ADR-0013), free."""
    _k, post, items = _carousel(client, generation, "End Card Bakery")
    price = client.post(f"/api/posts/{post}/reel/price", json={"shots": _shots(items), "end_card": True})
    assert price.json()["total_usd"] == 2.25  # the end card costs nothing
    r = client.post(
        f"/api/posts/{post}/reel", json={"shots": _shots(items), "transition": "cut", "end_card": True}
    )
    assert r.status_code == 202, r.text
    assert r.json()["end_card"] is True and len(reeling.requests) == 3  # no clip for the end card
    done = _wait_done(post, client)
    assert done["state"] == "ready", done
    card = reels.reel_config().end_card_seconds
    assert done["duration"] == pytest.approx(3 * 2.0 + card, abs=0.4)
    with get_sessionmaker()() as s:
        req = s.scalars(select(Artifact).where(Artifact.kind == "ReelRequest")).all()[-1]
    assert req.body["end_card_item_id"] == items[-1] and req.body["end_card_sha256"]


@needs_ffmpeg
def test_a_shot_that_stops_stops_the_reel_with_its_number_and_reason(
    client: TestClient,  # noqa: F811
    generation: dict,  # type: ignore[type-arg]  # noqa: F811
    reeling: video_gen.FakeVideoProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _k, post, items = _carousel(client, generation, "Stopped Reel Bakery", frames=2)
    reeling.checks_until_done = 2
    client.post(f"/api/posts/{post}/reel", json={"shots": _shots(items), "transition": "cut"})
    real = reeling.check
    monkeypatch.setattr(
        reeling,
        "check",
        lambda url, **kw: (
            video_gen.VideoStatus("failed", reason="Higgsfield could not make this video (nsfw)")
            if url.endswith("2")
            else real(url, **kw)
        ),
    )
    _wait_done(post, client)
    reel = _wait_done(post, client)
    assert reel["state"] == "needs_attention" and reel["url"] is None
    assert "shot 2" in reel["error"] and "nsfw" in reel["error"] and "Try those shots again" in reel["error"]
    assert [s["state"] for s in reel["shots"]] == ["ready", "needs_attention"]  # the good shot is kept


def test_a_reel_is_refused_before_anything_is_made(
    client: TestClient,  # noqa: F811
    generation: dict,  # type: ignore[type-arg]  # noqa: F811
    reeling: video_gen.FakeVideoProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(reels, "ffmpeg_available", lambda: True)
    k, post, items = _carousel(client, generation, "Refused Reel Bakery")
    url = f"/api/posts/{post}/reel"
    assert client.post(url, json={"shots": _shots(items[:1])}).status_code == 422  # a reel has two or more
    twice = client.post(url, json={"shots": _shots([items[0], items[0]])})
    assert twice.status_code == 422 and "twice" in twice.json()["detail"]
    assert client.post(url, json={"shots": _shots([str(uuid.uuid4()), items[0]])}).status_code == 404
    # Higgsfield cannot price it: nothing is sent.
    reeling.fail_estimate = True
    unpriced = client.post(url, json={"shots": _shots(items)})
    assert unpriced.status_code == 424 and "Nothing was made" in unpriced.json()["detail"]
    reeling.fail_estimate = False
    # The month's budget cannot cover the whole reel: refused up front, not shot by shot.
    with get_sessionmaker()() as s:
        set_budget(s, uuid.UUID(k["id"]), "workspace_month", month_key(datetime.now(UTC)), 1_000_000)
        s.commit()
    over = client.post(url, json={"shots": _shots(items)})
    assert over.status_code == 409 and "No video was made" in over.json()["detail"]
    assert reeling.requests == []  # not one shot was sent
    # No key, no reel.
    monkeypatch.delenv("ATHENA_HIGGSFIELD_API_KEY", raising=False)
    assert client.get("/api/reels").json()["available"] is False
    assert client.post(url, json={"shots": _shots(items)}).status_code == 409
    with get_sessionmaker()() as s:
        set_budget(s, uuid.UUID(k["id"]), "workspace_month", month_key(datetime.now(UTC)), None)
        s.commit()


def test_without_ffmpeg_the_page_says_so_instead_of_failing_later(
    client: TestClient,  # noqa: F811
    reeling: video_gen.FakeVideoProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    info = client.get("/api/reels").json()
    assert info["available"] is False and "ffmpeg" in info["note"]


# --- one stopped shot again (ADR-0038) ------------------------------------------------------------


def test_a_stopped_reel_can_resume_waiting_for_a_shot_made_again() -> None:
    from athena.orchestration.definitions import IllegalTransition

    m = get_machine("work_item.reel")
    assert m.next("assembling", "step_failed").to == "needs_attention"
    assert "needs_attention" not in m.final  # a stopped reel is resumable, not over
    assert m.next("needs_attention", "resume").to == "waiting"
    assert m.next("needs_attention", "cancel").to == "cancelled"
    for state in ("waiting", "assembling", "ready", "cancelled"):  # only a stopped reel resumes
        with pytest.raises(IllegalTransition):
            m.next(state, "resume")


def _stop_shots(
    reeling: video_gen.FakeVideoProvider, monkeypatch: pytest.MonkeyPatch, numbers: set[int]
) -> None:
    """Higgsfield stops the requests with these numbers (request 2 is shot 2 of the first reel)."""
    real = reeling.check
    monkeypatch.setattr(
        reeling,
        "check",
        lambda url, **kw: (
            video_gen.VideoStatus("failed", reason="Higgsfield could not make this video (nsfw)")
            if int(url.rsplit("/", 1)[1]) in numbers
            else real(url, **kw)
        ),
    )


def _stopped_reel(
    client: TestClient,  # noqa: F811
    generation: dict,  # type: ignore[type-arg]  # noqa: F811
    reeling: video_gen.FakeVideoProvider,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    *,
    frames: int = 3,
    stop: set[int] | None = None,
) -> tuple[dict, str, dict]:  # type: ignore[type-arg]
    k, post, items = _carousel(client, generation, name, frames=frames)
    reeling.checks_until_done = 2
    r = client.post(f"/api/posts/{post}/reel", json={"shots": _shots(items), "transition": "cut"})
    assert r.status_code == 202, r.text
    _stop_shots(reeling, monkeypatch, stop or {2})
    _wait_done(post, client)
    reel = _wait_done(post, client)
    assert reel["state"] == "needs_attention", reel
    return k, post, reel


@needs_ffmpeg
def test_one_stopped_shot_is_made_again_and_the_reel_is_joined(
    client: TestClient,  # noqa: F811
    generation: dict,  # type: ignore[type-arg]  # noqa: F811
    reeling: video_gen.FakeVideoProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    k, post, reel = _stopped_reel(client, generation, reeling, monkeypatch, "Again Reel Bakery")
    before = {s["index"]: s for s in reel["shots"]}
    assert [s["can_retry"] for s in reel["shots"]] == [False, True, False]  # only the stopped shot
    url = f"/api/posts/{post}/reels/{reel['id']}/shots/1/retry"
    price = client.get(url + "/price").json()  # Higgsfield's own price, shown before anything starts
    assert price["usd"] == 0.75 and price["priced_by"] == "Higgsfield" and price["funding_source"] == "agency"
    assert len(reeling.requests) == 3
    r = client.post(url)
    assert r.status_code == 202, r.text
    again = r.json()
    assert again["state"] == "waiting" and again["error"] is None  # the reel resumed
    assert len(reeling.requests) == 4  # one new request, for the one shot
    after = {s["index"]: s for s in again["shots"]}
    assert [s["state"] for s in again["shots"]] == ["ready", "rendering", "ready"]
    assert after[1]["clip_id"] != before[1]["clip_id"]  # a new clip for the stopped shot
    assert after[0]["clip_id"] == before[0]["clip_id"] and after[2]["clip_id"] == before[2]["clip_id"]
    assert [s["can_retry"] for s in again["shots"]] == [False, False, False]
    assert len(client.get(f"/api/posts/{post}").json()["reels"]) == 1  # one reel, not one per version
    done = _wait_done(post, client)
    assert done["state"] == "ready" and done["url"] and done["cost_usd"] == 2.25
    assert [s["state"] for s in done["shots"]] == ["ready"] * 3
    assert all(s["status"] == "succeeded" for s in done["steps"])
    with get_sessionmaker()() as s:
        usage = s.scalars(
            select(UsageEvent).where(
                UsageEvent.workspace_id == uuid.UUID(k["id"]), UsageEvent.provider == "higgsfield"
            )
        ).all()
        assert sum(u.cost_usd_micros for u in usage) == 2_250_000 and len(usage) == 3  # each clip once
        versions = sorted(
            a.body["version"]
            for a in s.scalars(select(Artifact).where(Artifact.kind == "ReelRequest"))
            if a.body["work_item_id"] == reel["id"]
        )
        assert versions == [1, 2]  # a new version of the request; the first is kept
        old = [
            a.body
            for a in s.scalars(select(Artifact).where(Artifact.kind == "VideoRequest"))
            if a.body["work_item_id"] == before[1]["clip_id"]
        ]
        assert len(old) == 1 and old[0]["reel_id"] == reel["id"] and old[0]["shot_index"] == 1


@needs_ffmpeg
def test_a_shot_that_stops_again_can_be_tried_again(
    client: TestClient,  # noqa: F811
    generation: dict,  # type: ignore[type-arg]  # noqa: F811
    reeling: video_gen.FakeVideoProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _k, post, reel = _stopped_reel(client, generation, reeling, monkeypatch, "Twice Reel Bakery", stop={2, 4})
    url = f"/api/posts/{post}/reels/{reel['id']}/shots/1/retry"
    assert client.post(url).status_code == 202
    _wait_done(post, client)
    second = _wait_done(post, client)
    assert second["state"] == "needs_attention" and "shot 2" in second["error"]
    assert second["shots"][1]["can_retry"] is True and second["shots"][0]["state"] == "ready"
    _stop_shots(reeling, monkeypatch, set())  # the third request goes through
    assert client.post(url).status_code == 202
    _wait_done(post, client)
    done = _wait_done(post, client)
    assert done["state"] == "ready" and done["url"]
    assert len(reeling.requests) == 5


def test_a_shot_that_has_not_stopped_cannot_be_tried_again(
    client: TestClient,  # noqa: F811
    generation: dict,  # type: ignore[type-arg]  # noqa: F811
    reeling: video_gen.FakeVideoProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(reels, "ffmpeg_available", lambda: True)
    _k, post, reel = _stopped_reel(client, generation, reeling, monkeypatch, "Fine Shot Reel Bakery")
    base = f"/api/posts/{post}/reels/{reel['id']}/shots"
    for ok_shot in (0, 2):  # the shots that finished
        refused = client.post(f"{base}/{ok_shot}/retry")
        assert refused.status_code == 409 and "has not stopped" in refused.json()["detail"]
        assert client.get(f"{base}/{ok_shot}/retry/price").status_code == 409
    assert client.post(f"{base}/9/retry").status_code == 404
    assert client.post(f"/api/posts/{post}/reels/{uuid.uuid4()}/shots/1/retry").status_code == 404
    assert len(reeling.requests) == 3  # nothing was sent


def test_a_shot_still_rendering_cannot_be_tried_again(
    client: TestClient,  # noqa: F811
    generation: dict,  # type: ignore[type-arg]  # noqa: F811
    reeling: video_gen.FakeVideoProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(reels, "ffmpeg_available", lambda: True)
    _k, post, items = _carousel(client, generation, "Rendering Reel Bakery", frames=2)
    reeling.checks_until_done = 99
    reel = client.post(f"/api/posts/{post}/reel", json={"shots": _shots(items)}).json()
    assert [s["state"] for s in reel["shots"]] == ["rendering"] * 2
    refused = client.post(f"/api/posts/{post}/reels/{reel['id']}/shots/0/retry")
    assert refused.status_code == 409 and len(reeling.requests) == 2


def test_trying_a_shot_again_is_budget_checked_like_the_first_time(
    client: TestClient,  # noqa: F811
    generation: dict,  # type: ignore[type-arg]  # noqa: F811
    reeling: video_gen.FakeVideoProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(reels, "ffmpeg_available", lambda: True)
    k, post, reel = _stopped_reel(client, generation, reeling, monkeypatch, "Budget Retry Bakery")
    url = f"/api/posts/{post}/reels/{reel['id']}/shots/1/retry"
    reeling.fail_estimate = True  # Higgsfield cannot price it: nothing is sent
    unpriced = client.post(url)
    assert unpriced.status_code == 424 and "Nothing was made" in unpriced.json()["detail"]
    reeling.fail_estimate = False
    with get_sessionmaker()() as s:  # the month has room for what was spent, not for another shot
        set_budget(s, uuid.UUID(k["id"]), "workspace_month", month_key(datetime.now(UTC)), 1_600_000)
        s.commit()
    over = client.post(url)
    assert over.status_code == 409 and "No video was made" in over.json()["detail"]
    assert len(reeling.requests) == 3  # not one new request
    still = client.get(f"/api/posts/{post}").json()["reels"][0]
    assert still["state"] == "needs_attention" and still["shots"][1]["clip_id"] == reel["shots"][1]["clip_id"]
    with get_sessionmaker()() as s:
        set_budget(s, uuid.UUID(k["id"]), "workspace_month", month_key(datetime.now(UTC)), None)
        s.commit()
    assert client.post(url).status_code == 202  # with room, it goes ahead


def test_trying_a_shot_again_needs_consent_for_people_like_the_first_time(
    client: TestClient,  # noqa: F811
    generation: dict,  # type: ignore[type-arg]  # noqa: F811
    reeling: video_gen.FakeVideoProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(reels, "ffmpeg_available", lambda: True)
    k, post, reel = _stopped_reel(client, generation, reeling, monkeypatch, "Consent Retry Bakery")
    with get_sessionmaker()() as s:  # the photos show people and consent is not (or no longer) on record
        for up in s.scalars(select(Upload).where(Upload.workspace_id == uuid.UUID(k["id"]))):
            up.shows_people, up.people_consent = True, False
        s.commit()
    refused = client.post(f"/api/posts/{post}/reels/{reel['id']}/shots/1/retry")
    assert refused.status_code == 409 and "consent" in refused.json()["detail"]
    assert refused.json()["detail"].startswith("Shot 2:") and len(reeling.requests) == 3


# --- which posts are suited to a reel (ADR-0038): advice only ------------------------------------

_VIDEO = {"instagram_reel": ["9:16"], "instagram_story": ["9:16"], "facebook_story": ["9:16"]}


def test_a_post_with_several_frames_and_a_video_placement_is_suited_to_a_reel() -> None:
    assert reels.reel_suggested(3, ["instagram_story"], _VIDEO)
    assert reels.reel_suggested(2, ["instagram_feed", "facebook_story"], _VIDEO)


def test_a_single_frame_post_is_not_suited_to_a_reel() -> None:
    assert not reels.reel_suggested(1, ["instagram_story"], _VIDEO)


def test_several_frames_without_a_video_placement_are_not_suited_to_a_reel() -> None:
    assert not reels.reel_suggested(4, ["instagram_feed", "facebook_feed"], _VIDEO)
    assert not reels.reel_suggested(4, [], _VIDEO)


def test_a_planning_video_channel_counts_as_a_video_placement() -> None:
    assert not reels.reel_suggested(2, ["tiktok"], _VIDEO)
    assert reels.reel_suggested(2, ["tiktok"], _VIDEO, ["tiktok"])


def test_the_frame_threshold_comes_from_the_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert reels.reel_config().suggest_min_frames == 2  # the shipped setting
    assert reels.reel_suggested(3, ["instagram_story"], _VIDEO, min_frames=3)
    assert not reels.reel_suggested(2, ["instagram_story"], _VIDEO, min_frames=3)
    cfg = tmp_path / "reel.yaml"
    cfg.write_text("suggest_min_frames: 4\n", encoding="utf-8")
    monkeypatch.setenv("ATHENA_REEL_CONFIG", str(cfg))
    reels.reel_config.cache_clear()
    try:
        assert not reels.reel_suggested(3, ["instagram_story"], _VIDEO)
        assert reels.reel_suggested(4, ["instagram_story"], _VIDEO)
    finally:
        monkeypatch.delenv("ATHENA_REEL_CONFIG")
        reels.reel_config.cache_clear()
