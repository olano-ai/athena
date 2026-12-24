"""Higgsfield API transport for Marketing Studio Image presets and Ads Studio batches (ADR-0048).

Same contract as video (ADR-0047): ``POST <endpoint>`` with an ``Idempotency-Key``, an estimate at
``POST estimate/<endpoint>``, a status URL to poll, outputs downloaded at once. Failed and moderated
requests are not charged, so spend is metered only after outputs arrive. The exact answer fields
could not be checked against Higgsfield's documentation when this was written, so the image URLs are
read tolerantly (``images``, ``image``, ``outputs`` or ``results``, as strings or ``{url}``) and the
request field names come from config/preset_routes.yaml.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from athena.llm.adapters import ProviderError, _Http, _key  # pyright: ignore[reportPrivateUsage]
from athena.llm.providers import ProviderFault
from athena.preset_routes import preset_config
from athena.tools.video_gen import usd_micros


class PresetRefused(Exception):
    """Higgsfield declined the request on safety grounds. Not retried; not charged."""


@dataclass
class PresetResult:
    request_id: str
    images: list[bytes]


class PresetProvider(Protocol):
    def estimate(self, endpoint: str, body: dict[str, Any]) -> int: ...

    def run(self, endpoint: str, body: dict[str, Any], idempotency_key: str) -> PresetResult: ...

    def list_presets(self) -> list[dict[str, Any]]: ...


def image_urls(state: dict[str, Any]) -> list[str]:
    out: list[str] = []
    for key in ("images", "image", "outputs", "results"):
        value = state.get(key)
        for item in value if isinstance(value, list) else [value]:  # pyright: ignore[reportUnknownVariableType]
            url = item.get("url") if isinstance(item, dict) else item  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
            if isinstance(url, str) and url.startswith("http"):
                out.append(url)
    return out


@dataclass
class HiggsfieldPresetProvider:
    http: _Http = field(default_factory=lambda: _Http("Higgsfield", timeout_s=120.0))
    transport: httpx.BaseTransport | None = None
    sleep: Callable[[float], None] = time.sleep

    def _auth(self) -> dict[str, str]:
        return {"Authorization": f"Key {_key('higgsfield')}"}

    def estimate(self, endpoint: str, body: dict[str, Any]) -> int:
        r = self.http.post(f"{preset_config().base_url}/estimate/{endpoint}", headers=self._auth(), body=body)
        return usd_micros(r.json().get("usd"))

    def list_presets(self) -> list[dict[str, Any]]:
        path = preset_config().families["marketing_studio_image"].presets_endpoint
        with httpx.Client(transport=self.transport, timeout=60.0) as c:
            r = c.get(f"{preset_config().base_url}/{path}", headers=self._auth())
        if r.status_code >= 400:
            raise ProviderError(f"Higgsfield answered {r.status_code} listing presets")
        data = r.json()
        found = data.get("presets", data) if isinstance(data, dict) else data  # pyright: ignore[reportUnknownVariableType]
        return [p for p in found if isinstance(p, dict)] if isinstance(found, list) else []  # pyright: ignore[reportUnknownVariableType]

    def run(self, endpoint: str, body: dict[str, Any], idempotency_key: str) -> PresetResult:
        cfg = preset_config()
        headers = {**self._auth(), "Idempotency-Key": idempotency_key}
        handle = self.http.post(f"{cfg.base_url}/{endpoint}", headers=headers, body=body).json()
        request_id = str(handle.get("request_id") or "")
        if not request_id:
            raise ProviderFault("Higgsfield returned no request id")
        status_url = str(handle.get("status_url") or f"{cfg.base_url}/requests/{request_id}/status")
        waited = 0
        with httpx.Client(transport=self.transport, timeout=60.0) as client:
            while waited <= cfg.timeout_seconds:
                s = client.get(status_url, headers=self._auth())
                if s.status_code >= 400:
                    raise ProviderError(f"Higgsfield status answered {s.status_code}")
                state = s.json()
                status = str(state.get("status", ""))
                if status == "completed":
                    urls = image_urls(state)
                    if not urls:
                        raise ProviderFault("Higgsfield finished without an image")
                    return PresetResult(
                        request_id, [client.get(u, follow_redirects=True).content for u in urls]
                    )
                if status == "nsfw":
                    raise PresetRefused("Higgsfield declined this on safety grounds.")
                if status in ("failed", "cancelled"):
                    raise ProviderFault(f"Higgsfield could not make this image ({status})")
                self.sleep(cfg.poll_seconds)
                waited += cfg.poll_seconds
        raise ProviderFault(f"Higgsfield did not finish within {cfg.timeout_seconds} s")


@dataclass
class FakePresetProvider:
    """Records requests; returns small PNGs. Prices 0.20 per image, like a per-image tariff."""

    requests: list[tuple[str, dict[str, Any]]] = field(default_factory=list[tuple[str, dict[str, Any]]])
    usd_per_image: str = "0.20"
    fail: bool = False
    refuse: bool = False
    fail_estimate: bool = False
    presets: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])

    def _png(self, n: int) -> bytes:
        import io

        from PIL import Image

        buf = io.BytesIO()
        Image.new("RGB", (400, 500), (40 + 20 * n, 90, 140)).save(buf, "PNG")
        return buf.getvalue()

    def count(self, body: dict[str, Any]) -> int:
        fields = preset_config().families["ads_studio"].fields
        return int(body.get(fields["count"], 1))

    def estimate(self, endpoint: str, body: dict[str, Any]) -> int:
        if self.fail_estimate:
            raise ProviderFault("Higgsfield estimate answered 503")
        n = self.count(body) if endpoint == preset_config().families["ads_studio"].endpoint else 1
        return usd_micros(float(self.usd_per_image) * n)

    def list_presets(self) -> list[dict[str, Any]]:
        return self.presets

    def run(self, endpoint: str, body: dict[str, Any], idempotency_key: str) -> PresetResult:
        self.requests.append((endpoint, body))
        if self.refuse:
            raise PresetRefused("Higgsfield declined this on safety grounds.")
        if self.fail:
            raise ProviderFault("Higgsfield could not make this image (failed)")
        n = self.count(body) if endpoint == preset_config().families["ads_studio"].endpoint else 1
        return PresetResult(f"img-{len(self.requests)}", [self._png(i) for i in range(n)])


PRESET_PROVIDERS: dict[str, PresetProvider] = {"higgsfield": HiggsfieldPresetProvider()}
