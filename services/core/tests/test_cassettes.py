"""Record/replay (ADR-0025): provider code runs against recorded responses, free and offline."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from athena.llm.adapters import _Http  # pyright: ignore[reportPrivateUsage]
from athena.testing.cassette import Cassette, CassetteMismatch, RecordingTransport, ReplayTransport
from athena.tools import video_gen

HERE = Path(__file__).parent / "cassettes"


def _provider(t: httpx.BaseTransport) -> video_gen.HiggsfieldVideoProvider:
    return video_gen.HiggsfieldVideoProvider(
        http=_Http("Higgsfield", transport=t), transport=t, sleep=lambda _s: None
    )


def test_higgsfield_submit_poll_and_download_replay(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ATHENA_HIGGSFIELD_API_KEY", "kid:ksecret")  # a dummy: nothing leaves the machine
    replay = ReplayTransport(Cassette.load(HERE / "higgsfield_image_to_video.json"))
    p = _provider(replay)
    cfg = video_gen.video_config()
    model = cfg.model(cfg.draft)
    body = video_gen.render_higgsfield(
        model, prompt="p", image_url="https://x/a.png", duration=5, ratio="9:16"
    )
    request_id, status_url = p.submit(model.endpoint, body, "idem")
    assert request_id.startswith("d7e6") and status_url.endswith("/status")
    assert p.check(status_url).state == "running"
    done = p.check(status_url)
    assert done.state == "completed" and done.data and done.data.startswith(b"\x00\x00\x00\x18ftyp")
    assert replay.finished  # every recorded call was used, in order


def test_a_request_the_cassette_does_not_expect_fails_loudly(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ATHENA_HIGGSFIELD_API_KEY", "kid:ksecret")
    p = _provider(ReplayTransport(Cassette.load(HERE / "higgsfield_image_to_video.json")))
    with pytest.raises(CassetteMismatch, match="expected POST"):
        p.check("https://platform.higgsfield.ai/requests/x/status")


def test_recording_scrubs_secrets_and_shortens_media(tmp_path: Path) -> None:
    def real(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith(".mp4"):
            return httpx.Response(200, content=b"\x00" * 100_000, headers={"content-type": "video/mp4"})
        return httpx.Response(200, json={"echo": "token kid:ksecret here", "request_id": "r1"})

    cassette = Cassette(tmp_path / "c.json")
    rec = RecordingTransport(cassette, scrub=["kid:ksecret"], inner=httpx.MockTransport(real))
    with httpx.Client(transport=rec) as c:
        c.post(
            "https://api.example/x", json={"key": "kid:ksecret"}, headers={"Authorization": "Key kid:ksecret"}
        )
        c.get("https://cdn.example/out.mp4")
    cassette.save()
    text = (tmp_path / "c.json").read_text()
    assert "ksecret" not in text and "Authorization" not in text and "[SCRUBBED]" in text
    media = json.loads(text)["interactions"][1]["response"]["body"]
    assert media["truncated"] and media["size"] == 100_000
