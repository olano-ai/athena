"""Pipeline steps: one module per step, inputs to artifact (CLAUDE.md layout)."""


def register_all() -> None:
    """Import the step modules so their @step registrations exist in this process (the worker)."""
    from athena.steps import (  # noqa: F401
        brand_library,
        competitor_ads,
        competitor_sites,
        export,
        planning,
        preset,
        production,
        reel,
        research,
        social,
        video,
    )
