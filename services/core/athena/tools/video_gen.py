"""Video generation transports (ADR-0008): Higgsfield's API, and a fake for tests.

Image to video only: the first frame is a picture Athena already made (or the client's photo), so
text and logos stay composited, never generated (ADR-0013). A submission returns a request id;
the step polls its status until the clip is ready, then downloads it. Keys come from the encrypted
credentials and are never logged (ADR-0028).

Prices are Higgsfield's, never ours (ADR-0064): ``estimate`` asks Higgsfield what the exact request
body will cost before it is sent, and that amount is what the budget checks use and what is metered.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlencode

import httpx
import yaml
from pydantic import BaseModel

from athena.config import find_upwards
from athena.llm.adapters import ProviderError, _Http, _key  # pyright: ignore[reportPrivateUsage]
from athena.llm.providers import ProviderFault


class VideoModel(BaseModel):
    ref: str
    label: str
    endpoint: str
    durations: list[int]
    ratios: list[str]
    send_ratio: bool = False
    sound: bool = False  # the endpoint takes sound: on|off


class VideoConfig(BaseModel):
    base_url: str
    poll_seconds: int = 10
    timeout_seconds: int = 900
    models: list[VideoModel]
    draft: str
    final: str

    def model(self, ref: str) -> VideoModel:
        return next(m for m in self.models if m.ref == ref)


@lru_cache
def video_config() -> VideoConfig:
    path = Path(os.environ.get("ATHENA_VIDEO_CONFIG") or find_upwards("config/video_generation.yaml"))
    return VideoConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {})


def nearest_duration(model: VideoModel, duration: int) -> int:
    return min(model.durations, key=lambda d: abs(d - duration))


def render_higgsfield(
    model: VideoModel, *, prompt: str, image_url: str, duration: int, ratio: str, sound: bool = False
) -> dict[str, Any]:
    """The request body for one image-to-video call. Pure, so its shape is snapshot-tested.

    Sound is sent explicitly (off unless asked): Higgsfield's default is on, and it changes the price.
    """
    body: dict[str, Any] = {"prompt": prompt[:2000], "image_url": image_url}
    body["duration"] = nearest_duration(model, duration)
    if model.send_ratio and ratio in model.ratios:
        body["aspect_ratio"] = ratio
    if model.sound:
        body["sound"] = "on" if sound else "off"
    return body


def usd_micros(raw: object) -> int:
    """Higgsfield's ``usd`` (a decimal string) in micro-dollars; ProviderFault if it is not a price."""
    try:
        value = Decimal(str(raw))
    except (InvalidOperation, ValueError):
        raise ProviderFault(f"Higgsfield answered an estimate that is not a price: {raw!r}") from None
    if not value.is_finite() or value < 0:
        raise ProviderFault(f"Higgsfield answered an estimate that is not a price: {raw!r}")
    return int((value * 1_000_000).to_integral_value())


@dataclass
class VideoResult:
    request_id: str
    data: bytes
    mime: str = "video/mp4"


@dataclass
class VideoStatus:
    """One look at a submitted request: still working, done (with the clip), or failed."""

    state: str  # running | completed | failed
    data: bytes | None = None
    reason: str = ""


class VideoProvider(Protocol):
    def estimate(self, endpoint: str, body: dict[str, Any]) -> int: ...

    def generate(self, endpoint: str, body: dict[str, Any], idempotency_key: str) -> VideoResult: ...

    def submit(
        self, endpoint: str, body: dict[str, Any], idempotency_key: str, webhook: str | None = None
    ) -> tuple[str, str]: ...

    def check(self, status_url: str, *, download: bool = True) -> VideoStatus: ...


@dataclass
class HiggsfieldVideoProvider:
    http: _Http = field(default_factory=lambda: _Http("Higgsfield", timeout_s=120.0))
    transport: httpx.BaseTransport | None = None
    sleep: Callable[[float], None] = time.sleep

    def estimate(self, endpoint: str, body: dict[str, Any]) -> int:
        """Higgsfield's price for this exact request, in micro-dollars, before anything is spent."""
        cfg = video_config()
        r = self.http.post(
            f"{cfg.base_url}/estimate/{endpoint}",
            headers={"Authorization": f"Key {_key('higgsfield')}"},
            body=body,
        )
        return usd_micros(r.json().get("usd"))

    def submit(
        self, endpoint: str, body: dict[str, Any], idempotency_key: str, webhook: str | None = None
    ) -> tuple[str, str]:
        """Start one request; returns (request id, status URL) without waiting for the clip.

        ``webhook`` is Athena's HTTPS address for Higgsfield to tell when the request ends (ADR-0008,
        ADR-0047), sent as the ``hf_webhook`` query parameter. It is only a hint: the reconciler
        stays as the fallback."""
        cfg = video_config()
        headers = {"Authorization": f"Key {_key('higgsfield')}", "Idempotency-Key": idempotency_key}
        url = f"{cfg.base_url}/{endpoint}"
        if webhook:
            url += "?" + urlencode({"hf_webhook": webhook})
        r = self.http.post(url, headers=headers, body=body)
        handle = r.json()
        request_id = str(handle.get("request_id") or "")
        if not request_id:
            raise ProviderFault("Higgsfield returned no request id")
        return request_id, str(handle.get("status_url") or f"{cfg.base_url}/requests/{request_id}/status")

    def check(self, status_url: str, *, download: bool = True) -> VideoStatus:
        """Look once at a submitted request; download the clip when it is ready, unless only the
        status is wanted (all the webhook and the reconciler need)."""
        auth = {"Authorization": f"Key {_key('higgsfield')}"}
        with httpx.Client(transport=self.transport, timeout=60.0) as client:
            s = client.get(status_url, headers=auth)
            if s.status_code >= 400:
                raise ProviderError(f"Higgsfield status answered {s.status_code}")
            state = s.json()
            status = str(state.get("status", ""))
            if status == "completed":
                url = str((state.get("video") or {}).get("url") or "")
                if not url:
                    return VideoStatus("failed", reason="Higgsfield finished without a video")
                if not download:
                    return VideoStatus("completed")
                return VideoStatus("completed", client.get(url, follow_redirects=True).content)
            if status in ("failed", "nsfw", "cancelled"):
                return VideoStatus("failed", reason=f"Higgsfield could not make this video ({status})")
            return VideoStatus("running")

    def generate(self, endpoint: str, body: dict[str, Any], idempotency_key: str) -> VideoResult:
        cfg = video_config()
        headers = {"Authorization": f"Key {_key('higgsfield')}", "Idempotency-Key": idempotency_key}
        r = self.http.post(f"{cfg.base_url}/{endpoint}", headers=headers, body=body)
        handle = r.json()
        request_id = str(handle.get("request_id") or "")
        status_url = str(handle.get("status_url") or f"{cfg.base_url}/requests/{request_id}/status")
        if not request_id:
            raise ProviderFault("Higgsfield returned no request id")
        waited = 0
        with httpx.Client(transport=self.transport, timeout=60.0) as client:
            while waited <= cfg.timeout_seconds:
                s = client.get(status_url, headers={"Authorization": headers["Authorization"]})
                if s.status_code >= 400:
                    raise ProviderError(f"Higgsfield status answered {s.status_code}")
                state = s.json()
                status = str(state.get("status", ""))
                if status == "completed":
                    url = str((state.get("video") or {}).get("url") or "")
                    if not url:
                        raise ProviderFault("Higgsfield finished without a video")
                    data = client.get(url, follow_redirects=True).content
                    return VideoResult(request_id, data)
                if status in ("failed", "nsfw", "cancelled"):
                    raise ProviderFault(f"Higgsfield could not make this video ({status})")
                self.sleep(cfg.poll_seconds)
                waited += cfg.poll_seconds
        raise ProviderFault(f"Higgsfield did not finish within {cfg.timeout_seconds} s")


MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64


@dataclass
class FakeVideoProvider:
    """Records requests and returns a tiny MP4-shaped payload. Prices like a per-second tariff."""

    requests: list[tuple[str, dict[str, Any]]] = field(default_factory=list[tuple[str, dict[str, Any]]])
    estimates: list[tuple[str, dict[str, Any]]] = field(default_factory=list[tuple[str, dict[str, Any]]])
    usd_per_second: str = "0.15"
    fail: bool = False
    fail_estimate: bool = False
    checks_until_done: int = 1  # submit/check: how many looks before the clip is ready
    looks: int = 0
    webhooks: list[str | None] = field(default_factory=list[str | None])
    clip: bytes = MP4  # what a finished request downloads as

    def submit(
        self, endpoint: str, body: dict[str, Any], idempotency_key: str, webhook: str | None = None
    ) -> tuple[str, str]:
        self.requests.append((endpoint, body))
        self.webhooks.append(webhook)
        if self.fail:
            raise ProviderFault("Higgsfield could not make this video (failed)")
        return f"req-{len(self.requests)}", f"fake://status/{len(self.requests)}"

    def estimate(self, endpoint: str, body: dict[str, Any]) -> int:
        self.estimates.append((endpoint, body))
        if self.fail_estimate:
            raise ProviderFault("Higgsfield estimate answered 503")
        per_second = Decimal(self.usd_per_second) * (2 if body.get("sound") == "on" else 1)
        return usd_micros(per_second * int(body.get("duration", 5)))

    def check(self, status_url: str, *, download: bool = True) -> VideoStatus:
        self.looks += 1
        if self.looks < self.checks_until_done:
            return VideoStatus("running")
        return VideoStatus("completed", self.clip if download else None)

    def generate(self, endpoint: str, body: dict[str, Any], idempotency_key: str) -> VideoResult:
        self.requests.append((endpoint, body))
        if self.fail:
            raise ProviderFault("Higgsfield could not make this video (failed)")
        return VideoResult(f"req-{len(self.requests)}", b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64)


VIDEO_PROVIDERS: dict[str, VideoProvider] = {"higgsfield": HiggsfieldVideoProvider()}
