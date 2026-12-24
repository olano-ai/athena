"""Image generation transports (ADR-0047, ADR-0017, ADR-0020): OpenAI's Images API and the Gemini API.

A transport takes a rendered ImageRequest and the reference image bytes, returns the image and the
usage the provider reported, and nothing else: routing, estimates, metering and budgets belong to
the step. Credentials resolve at call time (ADR-0053) and are never logged. A refusal on safety
grounds is an ImageRefused, which the step turns into a blocker; a fault (timeouts, 5xx, 429 after
retries, a missing key) is a ProviderFault, which moves the step to the next model.
"""

from __future__ import annotations

import base64
import io
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx
from PIL import Image

from athena.llm.adapters import ProviderError, _Http, _key
from athena.llm.providers import ProviderFault
from athena.renderers.image_prompts import ImageRequest


class ImageRefused(Exception):
    """The provider declined this request (safety or policy). Not retried, not switched."""


@dataclass(frozen=True)
class GeneratedImage:
    data: bytes
    mime: str
    width: int
    height: int
    input_tokens: int
    output_tokens: int
    image_input_tokens: int = 0


class ImageProvider(Protocol):
    def generate(self, request: ImageRequest, references: list[tuple[bytes, str]]) -> GeneratedImage: ...


IMAGE_PROVIDERS: dict[str, ImageProvider] = {}


def register_image_provider(name: str, provider: ImageProvider) -> None:
    IMAGE_PROVIDERS[name] = provider


def _decode(b64: str, mime_hint: str) -> GeneratedImage:
    data = base64.b64decode(b64)
    try:
        with Image.open(io.BytesIO(data)) as im:
            w, h = im.size
            fmt = (im.format or "PNG").lower()
    except Exception as exc:  # noqa: BLE001
        raise ProviderFault("the provider returned something that is not an image") from exc
    mime = {"jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp"}.get(fmt, mime_hint)
    return GeneratedImage(data, mime, w, h, 0, 0)


def _supports(model_id: str, capability: str) -> bool:
    from athena.llm.routing import models_file

    model = models_file().by_ref().get(f"openai/{model_id}")
    return bool(model and capability in model.capabilities)


@dataclass
class OpenAIImageProvider:
    """POST /v1/images/generations (JSON), or /v1/images/edits (multipart) when references are sent.
    Facts checked 2026-11-07 on developers.openai.com: GPT Image models return b64_json; usage has
    input_tokens, output_tokens and input_tokens_details.image_tokens."""

    http: _Http = field(default_factory=lambda: _Http("OpenAI Images", timeout_s=240.0))
    base: str = "https://api.openai.com/v1/images"

    def generate(self, request: ImageRequest, references: list[tuple[bytes, str]]) -> GeneratedImage:
        headers = {"Authorization": f"Bearer {_key('openai')}"}
        try:
            if references:
                files: list[tuple[str, tuple[str, bytes, str]]] = [
                    ("image[]", (f"ref{i}.{m.split('/')[-1]}", blob, m))
                    for i, (blob, m) in enumerate(references)
                ]
                data: dict[str, Any] = {
                    "model": request.model_id,
                    "prompt": request.prompt,
                    **{k: str(v) for k, v in request.params.items() if k != "n"},
                }
                # Only models that accept it get input_fidelity (config/models.yaml capabilities): GPT
                # Image 2.5 Flare refuses the whole edit if it is sent (seen 2026-11-08).
                if _supports(request.model_id, "input_fidelity"):
                    data["input_fidelity"] = "high"
                try:
                    r = self.http.post(f"{self.base}/edits", headers=headers, data=data, files=files)
                except ProviderError as exc:
                    if "input_fidelity" not in str(exc) or "input_fidelity" not in data:
                        raise
                    data.pop("input_fidelity")  # the model's support changed: once more without it
                    r = self.http.post(f"{self.base}/edits", headers=headers, data=data, files=files)
            else:
                body = {"model": request.model_id, "prompt": request.prompt, **request.params}
                r = self.http.post(f"{self.base}/generations", headers=headers, body=body)
        except ProviderError as exc:
            text = str(exc).lower()
            if "moderation" in text or "safety" in text or "content_policy" in text:
                raise ImageRefused("OpenAI declined this image on safety grounds.") from exc
            raise
        payload = r.json()
        items = payload.get("data") or []
        if not items or not items[0].get("b64_json"):
            raise ProviderFault("OpenAI returned no image")
        img = _decode(items[0]["b64_json"], "image/png")
        usage = payload.get("usage") or {}
        details = usage.get("input_tokens_details") or {}
        image_in = int(details.get("image_tokens", 0))
        return GeneratedImage(
            img.data,
            img.mime,
            img.width,
            img.height,
            input_tokens=int(usage.get("input_tokens", 0)) - image_in,
            output_tokens=int(usage.get("output_tokens", 0)),
            image_input_tokens=image_in,
        )


@dataclass
class GeminiImageProvider:
    """generateContent with an IMAGE response modality and imageConfig (aspectRatio, imageSize).
    Facts checked 2026-11-07 on ai.google.dev: candidates[].content.parts[].inlineData carries the
    image; usageMetadata has promptTokenCount and candidatesTokenCount."""

    http: _Http = field(default_factory=lambda: _Http("Google Gemini Images", timeout_s=240.0))
    base: str = "https://generativelanguage.googleapis.com/v1beta/models"

    def generate(self, request: ImageRequest, references: list[tuple[bytes, str]]) -> GeneratedImage:
        parts: list[dict[str, Any]] = [{"text": request.prompt}]
        parts += [
            {"inlineData": {"mimeType": mime, "data": base64.b64encode(blob).decode()}}
            for blob, mime in references
        ]
        body = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"responseModalities": ["IMAGE"], "imageConfig": dict(request.params)},
        }
        url = f"{self.base}/{request.model_id}:generateContent"
        r = self.http.post(url, headers={"x-goog-api-key": _key("google_ai")}, body=body)
        payload = r.json()
        feedback = payload.get("promptFeedback") or {}
        if feedback.get("blockReason"):
            raise ImageRefused(f"Gemini declined this image ({feedback['blockReason']}).")
        candidates = payload.get("candidates") or []
        if not candidates:
            raise ProviderFault("Gemini returned no candidates")
        cand = candidates[0]
        reason = str(cand.get("finishReason") or "")
        inline = next(
            (p["inlineData"] for p in cand.get("content", {}).get("parts", []) if p.get("inlineData")), None
        )
        if inline is None:
            if reason and reason not in ("STOP", "MAX_TOKENS"):
                raise ImageRefused(f"Gemini declined this image ({reason}).")
            raise ProviderFault("Gemini returned no image")
        img = _decode(inline["data"], str(inline.get("mimeType") or "image/png"))
        usage = payload.get("usageMetadata") or {}
        prompt_tokens = int(usage.get("promptTokenCount", 0))
        image_in = 560 * len(references) if references else 0  # Gemini bills 560 tokens per input image
        return GeneratedImage(
            img.data,
            img.mime,
            img.width,
            img.height,
            input_tokens=max(0, prompt_tokens - image_in),
            output_tokens=int(usage.get("candidatesTokenCount", 0)),
            image_input_tokens=min(image_in, prompt_tokens),
        )


@dataclass
class FakeImageProvider:
    """For tests: paints a flat colour at the asked size, or raises what the script says."""

    colour: str = "#b5452b"
    paint: Callable[[Image.Image], None] | None = None  # extra marks, e.g. clutter where text goes
    replies: list[Exception] = field(default_factory=list[Exception])
    requests: list[ImageRequest] = field(default_factory=list[ImageRequest])
    references: list[int] = field(default_factory=list[int])
    reference_images: list[bytes] = field(default_factory=list[bytes])  # each call's first reference
    output_tokens: int = 1000

    def generate(self, request: ImageRequest, references: list[tuple[bytes, str]]) -> GeneratedImage:
        self.requests.append(request)
        self.references.append(len(references))
        if references:
            self.reference_images.append(references[0][0])
        if self.replies:
            raise self.replies.pop(0)
        if request.out_width and request.out_height:
            w, h = request.out_width, request.out_height
        else:
            ratio = str(request.params.get("aspectRatio", "1:1"))
            w, h = {"1:1": (1024, 1024), "4:5": (928, 1152), "9:16": (768, 1376), "16:9": (1376, 768)}[ratio]
        buf = io.BytesIO()
        img = Image.new("RGB", (w, h), self.colour)
        if self.paint:
            self.paint(img)
        img.save(buf, "PNG")
        return GeneratedImage(
            buf.getvalue(), "image/png", w, h, 120, self.output_tokens, 600 * len(references)
        )


def register_defaults() -> None:
    register_image_provider("openai", OpenAIImageProvider())
    register_image_provider("google_ai", GeminiImageProvider())


__all__ = [
    "IMAGE_PROVIDERS",
    "FakeImageProvider",
    "GeminiImageProvider",
    "GeneratedImage",
    "ImageProvider",
    "ImageRefused",
    "OpenAIImageProvider",
    "ProviderFault",
    "httpx",
    "register_defaults",
    "register_image_provider",
]
