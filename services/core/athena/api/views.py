"""Provenance by role (ADR-0033): three serialisations, chosen on the server, never only hidden in the UI.

- ``client``: what a client reviewer may see: no costs, no providers, models or prompts.
- ``staff``: costs and who did what, in plain language; no model, renderer or prompt internals.
- ``advanced``: everything, for admins and for staff who turn on the Advanced view.

A request asks for a view with the ``X-Athena-View`` header; a role can only narrow what it may see,
never widen it beyond its own ceiling.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import Depends, Header

from athena.api.deps import SignedIn
from athena.schemas.api import PostSet

View = Literal["client", "staff", "advanced"]
CEILING: dict[str, View] = {
    "admin": "advanced",
    "approver": "advanced",
    "producer": "advanced",
    "client": "client",
}
DEFAULT: dict[str, View] = {"admin": "advanced", "approver": "staff", "producer": "staff", "client": "client"}
ORDER: dict[View, int] = {"client": 0, "staff": 1, "advanced": 2}


def view_for(role: str, requested: str | None) -> View:
    ceiling = CEILING.get(role, "client")
    if requested in ORDER:
        asked: View = requested  # type: ignore[assignment]
        return asked if ORDER[asked] <= ORDER[ceiling] else ceiling
    return DEFAULT.get(role, "client")


def current_view(signed_in: SignedIn, x_athena_view: Annotated[str | None, Header()] = None) -> View:
    user, _ = signed_in
    return view_for(user.role, x_athena_view)


CurrentView = Annotated[View, Depends(current_view)]


def scrub_post_set(ps: PostSet, view: View) -> PostSet:
    """Remove what this view may not see. Pure; the tests call it directly."""
    if view == "advanced":
        return ps
    out = ps.model_copy(deep=True)
    if view == "client":
        out.cost_usd = 0.0
    for item in out.items:
        g = item.generation
        if g is None:
            continue
        if view == "client":
            item.generation = None
            continue
        g.provider, g.model, g.renderer, g.prompt = None, None, None, None
        g.skipped = []
    return out
