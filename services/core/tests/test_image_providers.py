"""Image transports against mocked HTTP: request shape, parsing, usage, refusals and faults."""

import base64
import io
import json
from collections.abc import Callable

import httpx
import pytest
from PIL import Image

from athena.llm.adapters import _Http
from athena.llm.providers import ProviderFault
from athena.renderers.image_prompts import ImageRequest
from athena.tools.image_gen import GeminiImageProvider, ImageRefused, OpenAIImageProvider


@pytest.fixture(autouse=True)
def keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ATHENA_OPENAI_API_KEY", "openai-test-key")
    monkeypatch.setenv("ATHENA_GOOGLE_AI_API_KEY", "google-test-key")


def _png(w: int = 64, h: int = 80) -> str:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), "#b5452b").save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


def _http(name: str, handler: Callable[[httpx.Request], httpx.Response]) -> _Http:
    return _Http(name, transport=httpx.MockTransport(handler), sleep=lambda _s: None)


GPT = ImageRequest(
    provider="openai",
    model_id="gpt-image-2.5-flare",
    renderer="gpt_image@1.0",
    prompt="A tin of tarts.",
    size="1088x1360",
    quality="high",
    params={"size": "1088x1360", "quality": "high", "output_format": "png", "n": 1},
    out_width=1088,
    out_height=1360,
)
NANO = ImageRequest(
    provider="google_ai",
    model_id="gemini-3-pro-image",
    renderer="nano_banana@1.0",
    prompt="A tin of tarts.",
    size="4:5 at 2K",
    quality="2K",
    params={"aspectRatio": "4:5", "imageSize": "2K"},
)


def test_openai_generations_without_references_is_json() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "data": [{"b64_json": _png()}],
                "usage": {
                    "input_tokens": 40,
                    "output_tokens": 6000,
                    "input_tokens_details": {"image_tokens": 0},
                },
            },
        )

    out = OpenAIImageProvider(http=_http("OpenAI Images", handler)).generate(GPT, [])
    assert (out.width, out.height, out.mime) == (64, 80, "image/png")
    assert (out.input_tokens, out.output_tokens, out.image_input_tokens) == (40, 6000, 0)
    assert seen[0].url.path == "/v1/images/generations"
    body = json.loads(seen[0].content)
    assert body == {
        "model": "gpt-image-2.5-flare",
        "prompt": "A tin of tarts.",
        "size": "1088x1360",
        "quality": "high",
        "output_format": "png",
        "n": 1,
    }
    assert seen[0].headers["authorization"] == "Bearer openai-test-key"


def test_openai_edits_with_references_is_multipart_and_splits_image_tokens() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "data": [{"b64_json": _png()}],
                "usage": {
                    "input_tokens": 700,
                    "output_tokens": 6000,
                    "input_tokens_details": {"image_tokens": 650},
                },
            },
        )

    out = OpenAIImageProvider(http=_http("OpenAI Images", handler)).generate(
        GPT, [(b"jpegbytes", "image/jpeg")]
    )
    assert (out.input_tokens, out.image_input_tokens) == (50, 650)
    req = seen[0]
    assert req.url.path == "/v1/images/edits"
    assert req.headers["content-type"].startswith("multipart/form-data")
    raw = req.content
    assert b'name="image[]"; filename="ref0.jpeg"' in raw and b"jpegbytes" in raw
    # GPT Image 2.5 Flare refuses input_fidelity (seen 2026-11-08): only models that support it get it.
    assert b'name="input_fidelity"' not in raw and b'name="quality"\r\n\r\nhigh' in raw
    assert b'name="n"' not in raw


def test_an_edit_survives_a_model_refusing_input_fidelity(monkeypatch: pytest.MonkeyPatch) -> None:
    """The edit sends the current picture as image 1; a refused parameter is dropped, not fatal."""
    from athena.tools import image_gen

    monkeypatch.setattr(image_gen, "_supports", lambda model_id, cap: True)  # config says it supports it
    seen: list[bytes] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.content)
        if b'name="input_fidelity"' in request.content:
            return httpx.Response(
                400,
                json={
                    "error": {
                        "message": "The model does not support the 'input_fidelity' parameter.",
                        "param": "input_fidelity",
                        "code": "invalid_input_fidelity_model",
                    }
                },
            )
        return httpx.Response(200, json={"data": [{"b64_json": _png()}], "usage": {}})

    current = b"the-current-picture"
    out = OpenAIImageProvider(http=_http("OpenAI Images", handler)).generate(GPT, [(current, "image/jpeg")])
    assert out.width == 64 and len(seen) == 2  # refused once, then made without the parameter
    assert current in seen[1] and b'name="input_fidelity"' not in seen[1]


def test_openai_moderation_refusal_is_not_a_fault() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={
                "error": {
                    "code": "moderation_blocked",
                    "message": "Your request was rejected by the safety system.",
                }
            },
        )

    with pytest.raises(ImageRefused):
        OpenAIImageProvider(http=_http("OpenAI Images", handler)).generate(GPT, [])

    def down(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    with pytest.raises(ProviderFault):
        OpenAIImageProvider(http=_http("OpenAI Images", down)).generate(GPT, [])


def test_gemini_asks_for_an_image_and_reads_inline_data() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"text": "Here it is."},
                                {"inlineData": {"mimeType": "image/png", "data": _png()}},
                            ]
                        },
                        "finishReason": "STOP",
                    }
                ],
                "usageMetadata": {"promptTokenCount": 600, "candidatesTokenCount": 1120},
            },
        )

    out = GeminiImageProvider(http=_http("Gemini", handler)).generate(NANO, [(b"jpegbytes", "image/jpeg")])
    assert (out.width, out.height) == (64, 80)
    assert (out.input_tokens, out.output_tokens, out.image_input_tokens) == (40, 1120, 560)
    req = seen[0]
    assert req.url.path.endswith("/models/gemini-3-pro-image:generateContent")
    assert req.headers["x-goog-api-key"] == "google-test-key"
    body = json.loads(req.content)
    assert body["generationConfig"] == {
        "responseModalities": ["IMAGE"],
        "imageConfig": {"aspectRatio": "4:5", "imageSize": "2K"},
    }
    parts = body["contents"][0]["parts"]
    assert parts[0] == {"text": "A tin of tarts."}
    assert parts[1]["inlineData"] == {
        "mimeType": "image/jpeg",
        "data": base64.b64encode(b"jpegbytes").decode(),
    }


def test_gemini_safety_block_is_a_refusal() -> None:
    def blocked(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"promptFeedback": {"blockReason": "PROHIBITED_CONTENT"}})

    with pytest.raises(ImageRefused):
        GeminiImageProvider(http=_http("Gemini", blocked)).generate(NANO, [])

    def no_image(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {"content": {"parts": [{"text": "I cannot."}]}, "finishReason": "IMAGE_SAFETY"}
                ]
            },
        )

    with pytest.raises(ImageRefused):
        GeminiImageProvider(http=_http("Gemini", no_image)).generate(NANO, [])
