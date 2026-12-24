"""athena-image and athena-video (ADR-0017): read-only, keyless, every tool a library function."""

from __future__ import annotations

import json

import anyio
import pytest
from mcp import Client

from athena.mcp import image as mcp_image
from athena.mcp import video as mcp_video
from athena.tools import video_gen


def _text(result: object) -> str:
    return result.content[0].text  # type: ignore[attr-defined,no-any-return]


def test_athena_image_lists_models_and_previews_a_request_without_calling_a_provider() -> None:
    async def go() -> None:
        async with Client(mcp_image.server) as client:
            tools = (await client.list_tools()).tools
            assert {t.name for t in tools} == set(mcp_image.TOOLS)  # each tool is a library function
            assert all(t.annotations and t.annotations.read_only_hint for t in tools)
            assert all(t.description for t in tools)
            models = json.loads(_text(await client.call_tool("list_image_models", {})))
            assert models and all(m["ref"].count("/") == 1 for m in models)
            ref = models[0]["ref"]
            shown = json.loads(
                _text(
                    await client.call_tool(
                        "preview_image_request", {"model": ref, "prompt": "A bowl of laksa", "ratio": "4:5"}
                    )
                )
            )
            assert shown["model"] == ref and shown["estimate_usd"] > 0 and "laksa" in shown["prompt"]
            bad = await client.call_tool("preview_image_request", {"model": "no/such", "prompt": "x"})
            assert bad.is_error and "not an image model" in _text(bad)
            wrong = await client.call_tool(
                "preview_image_request", {"model": ref, "prompt": "x", "ratio": "3:2"}
            )
            assert wrong.is_error

    anyio.run(go)


def test_athena_video_lists_models_and_previews_a_body() -> None:
    cfg = video_gen.video_config()

    async def go() -> None:
        async with Client(mcp_video.server) as client:
            tools = (await client.list_tools()).tools
            assert {t.name for t in tools} == set(mcp_video.TOOLS)
            assert all(t.annotations and t.annotations.read_only_hint for t in tools)
            models = json.loads(_text(await client.call_tool("list_video_models", {})))
            assert {m["role"] for m in models} >= {"draft", "final"}
            args = {
                "model": cfg.draft,
                "prompt": "Steam rises",
                "image_url": "https://x.test/a.png",
                "duration_s": 6,
            }
            shown = json.loads(_text(await client.call_tool("preview_video_request", args)))
            assert shown["endpoint"] == cfg.model(cfg.draft).endpoint and shown["body"]["duration"] in (5, 10)
            args["image_url"] = "file:///etc/passwd"
            bad = await client.call_tool("preview_video_request", args)
            assert bad.is_error and "http(s)" in _text(bad)

    anyio.run(go)


@pytest.mark.parametrize("module", [mcp_image, mcp_video])
def test_no_spend_capable_tool_is_exposed(module: object) -> None:
    """Generation and submission spend money; they wait for the agency API's keys and budget checks."""
    names = set(module.TOOLS)  # type: ignore[attr-defined]
    assert not {n for n in names if n.startswith(("generate", "submit", "create"))}
