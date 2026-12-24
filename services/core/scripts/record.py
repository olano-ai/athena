"""Refresh a provider cassette (ADR-0025). Deliberate and paid: run by a person, never in CI.

    uv run python scripts/record.py higgsfield     # one draft image-to-video clip, about US$0.50
    ATHENA_RECORD=1 uv run python scripts/record.py llm [provider]   # one tiny model call, under US$0.01

Needs the provider's key in the environment. Secrets are scrubbed before the file is written;
review the diff before committing it.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from athena.llm.adapters import _Http  # pyright: ignore[reportPrivateUsage]
from athena.testing.cassette import Cassette, RecordingTransport
from athena.tools import video_gen

CASSETTES = Path(__file__).resolve().parents[1] / "tests" / "cassettes"
SAMPLE_IMAGE = "https://upload.wikimedia.org/wikipedia/commons/3/3f/Fronalpstock_big.jpg"


def higgsfield() -> None:
    key = os.environ.get("ATHENA_HIGGSFIELD_API_KEY", "")
    if not key:
        sys.exit("Set ATHENA_HIGGSFIELD_API_KEY first.")
    cassette = Cassette(CASSETTES / "higgsfield_image_to_video.json", meta={"provider": "higgsfield"})
    rec = RecordingTransport(cassette, scrub=[key, *key.split(":")])
    provider = video_gen.HiggsfieldVideoProvider(http=_Http("Higgsfield", transport=rec), transport=rec)
    cfg = video_gen.video_config()
    model = cfg.model(cfg.draft)
    body = video_gen.render_higgsfield(
        model, prompt="Clouds drift slowly", image_url=SAMPLE_IMAGE, duration=5, ratio="16:9"
    )
    provider.generate(model.endpoint, body, "athena-record")
    cassette.save()
    print(f"wrote {cassette.path} ({len(cassette.interactions)} calls); review the diff before committing")


def llm() -> None:
    """One small structured answer from a real model, recorded as the cassette tests/test_llm_cassettes
    can replay. The key comes from the environment or Settings; ATHENA_RECORD=1 is the opt-in."""
    from athena.llm import adapters
    from athena.llm.providers import CompletionRequest, Message
    from athena.testing.llm_cassette import LLMCassette, RecordingProvider

    provider = sys.argv[2] if len(sys.argv) > 2 else "openai"
    adapters.register_defaults()
    from athena.evals.live_smoke import SCHEMA, cheapest
    from athena.llm.providers import PROVIDERS

    model = cheapest(provider, "structured")
    if model is None or provider not in PROVIDERS:
        sys.exit(f"No text model for {provider!r} in config/models.yaml.")
    cassette = LLMCassette(CASSETTES / f"llm_{provider}_hello.json", meta={"provider": provider})
    keys = [v for k, v in os.environ.items() if k.startswith("ATHENA_") and k.endswith("_API_KEY")]
    recorder = RecordingProvider(PROVIDERS[provider], cassette, scrub=keys)
    request = CompletionRequest(
        model.model_id,
        "Reply with a JSON object holding one short word.",
        [Message("user", "Say hello in one word.")],
        SCHEMA,
        max_output_tokens=40,
    )
    recorder.complete(request)
    cassette.save()
    print(f"wrote {cassette.path}; review the diff before committing")


if __name__ == "__main__":
    {"higgsfield": higgsfield, "llm": llm}[sys.argv[1] if len(sys.argv) > 1 else "higgsfield"]()
