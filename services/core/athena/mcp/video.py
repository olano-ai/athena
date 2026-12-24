"""athena-video: Athena's video models as a read-only MCP server (ADR-0017, ADR-0008, ADR-0047).

Read-only, free and keyless: it lists the Higgsfield clip models Athena offers and shows the request
body a clip would send, without calling Higgsfield. Submitting, polling and downloading a clip are
not exposed: a clip costs money, and outside the app that needs the agency API's keys and budget
checks (ADR-0017, ADR-0044), a later phase. Prices are not kept in config (ADR-0064): Higgsfield
prices each exact request, so a price appears only when the app asks it.

    claude mcp add athena-video -- uv run --directory services/core python -m athena.mcp.video
"""

from __future__ import annotations

import json
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from athena.tools import video_gen

server = MCPServer(
    name="athena-video",
    instructions=(
        "Athena's video clip models and request shapes. Read-only: it never calls Higgsfield and never "
        "makes a clip. Use it to choose a model, a length and a ratio."
    ),
)
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)


def list_video_models() -> list[dict[str, Any]]:
    """The clip models Athena offers: reference, label, the lengths in seconds, the ratios, whether the
    model takes sound, and which one is the draft and which the final."""
    cfg = video_gen.video_config()
    return [
        {
            "ref": m.ref,
            "label": m.label,
            "durations_s": m.durations,
            "ratios": m.ratios,
            "takes_sound": m.sound,
            "role": "draft" if m.ref == cfg.draft else "final" if m.ref == cfg.final else None,
        }
        for m in cfg.models
    ]


def preview_video_request(
    model: str, prompt: str, image_url: str, duration_s: int = 5, ratio: str = "9:16", sound: bool = False
) -> dict[str, Any]:
    """The endpoint and request body one image-to-video clip would send, without sending it. The
    length is moved to the nearest one the model offers."""
    cfg = video_gen.video_config()
    chosen = next((m for m in cfg.models if m.ref == model), None)
    if chosen is None:
        raise ToolError(
            f"{model!r} is not a video model; the choices are: {', '.join(m.ref for m in cfg.models)}"
        )
    if not image_url.startswith(("http://", "https://")):
        raise ToolError("image_url must be an http(s) address")
    if ratio not in chosen.ratios:
        raise ToolError(f"{chosen.label} offers the ratios {', '.join(chosen.ratios)}")
    body = video_gen.render_higgsfield(
        chosen, prompt=prompt, image_url=image_url, duration=duration_s, ratio=ratio, sound=sound
    )
    return {"model": chosen.ref, "endpoint": chosen.endpoint, "body": body}


@server.tool(name="list_video_models", annotations=READ_ONLY)
def _list_video_models() -> str:
    """List the video clip models Athena offers, with their lengths, ratios and sound option."""
    return json.dumps(list_video_models(), indent=2)


@server.tool(name="preview_video_request", annotations=READ_ONLY)
def _preview_video_request(
    model: str, prompt: str, image_url: str, duration_s: int = 5, ratio: str = "9:16", sound: bool = False
) -> str:
    """Show the endpoint and body one image-to-video clip would send to Higgsfield, without sending it.
    `model` is a reference from list_video_models."""
    return json.dumps(preview_video_request(model, prompt, image_url, duration_s, ratio, sound), indent=2)


TOOLS = {"list_video_models": list_video_models, "preview_video_request": preview_video_request}


if __name__ == "__main__":
    server.run("stdio")
