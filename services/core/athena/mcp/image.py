"""athena-image: Athena's picture models as a read-only MCP server (ADR-0017, ADR-0047).

Read-only, free and keyless: it lists the image models Athena routes to and shows what a picture
request would cost and exactly what would be sent to the provider, without calling the provider.
Nothing is generated here. Generation spends money, so outside the app it needs the agency API's keys
and budget checks (ADR-0017, ADR-0044, ADR-0058), a later phase; the tools that would spend are not
exposed. Every tool is a function in ``athena.renderers.image_prompts`` or the model catalogue.

Run it for a local agent runtime over stdio, for example Claude Code:

    claude mcp add athena-image -- uv run --directory services/core python -m athena.mcp.image
"""

from __future__ import annotations

import json
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from athena.llm.routing import ModelRef, models_file
from athena.renderers.image_prompts import Unrenderable, render_studio

server = MCPServer(
    name="athena-image",
    instructions=(
        "Athena's image models, prices and request shapes. Read-only: it never calls a provider and "
        "never generates a picture. Use it to choose a model and to see what a request would cost."
    ),
)
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)


def image_models() -> list[ModelRef]:
    return [m for m in models_file().catalogue if "image_generation" in m.capabilities]


def _model(ref: str) -> ModelRef:
    found = {m.ref: m for m in image_models()}.get(ref)
    if found is None:
        raise ToolError(
            f"{ref!r} is not an image model; the choices are: {', '.join(m.ref for m in image_models())}"
        )
    return found


def list_image_models() -> list[dict[str, Any]]:
    """The image models Athena can route to: reference, label, provider, the sizes or qualities each
    prices, and when its prices were last checked."""
    return [
        {
            "ref": m.ref,
            "label": m.label or m.model_id,
            "provider": m.provider,
            "qualities": sorted(m.image_tokens),
            "prices_checked": m.checked.isoformat(),
        }
        for m in image_models()
    ]


def preview_image_request(
    model: str, prompt: str, ratio: str = "1:1", purpose: str = "draft", reference_count: int = 0
) -> dict[str, Any]:
    """What a picture request would send and cost, without sending it: the provider's parameters, the
    final prompt text and an estimate in US dollars (before any reference-image or retry costs)."""
    if purpose not in ("draft", "final"):
        raise ToolError("purpose must be 'draft' or 'final'")
    chosen = _model(model)
    try:
        request = render_studio(prompt, chosen, ratio=ratio, purpose=purpose, reference_count=reference_count)
    except Unrenderable as exc:
        raise ToolError(str(exc)) from exc
    return {
        "model": chosen.ref,
        "renderer": request.renderer,
        "prompt": request.prompt,
        "parameters": request.params,
        "reference_images": request.reference_count,
        "estimate_usd": round(request.estimate_usd_micros(chosen) / 1_000_000, 4),
        "prices_checked": chosen.checked.isoformat(),
    }


@server.tool(name="list_image_models", annotations=READ_ONLY)
def _list_image_models() -> str:
    """List the picture models Athena can route to, with each one's provider, qualities and the date its
    prices were checked."""
    return json.dumps(list_image_models(), indent=2)


@server.tool(name="preview_image_request", annotations=READ_ONLY)
def _preview_image_request(
    model: str, prompt: str, ratio: str = "1:1", purpose: str = "draft", reference_count: int = 0
) -> str:
    """Show what one picture would cost and what would be sent to the provider, without generating it.
    `model` is a reference from list_image_models; `ratio` is 1:1, 4:5, 9:16 or 16:9; `purpose` is
    'draft' or 'final'."""
    return json.dumps(preview_image_request(model, prompt, ratio, purpose, reference_count), indent=2)


TOOLS = {"list_image_models": list_image_models, "preview_image_request": preview_image_request}


if __name__ == "__main__":
    server.run("stdio")
