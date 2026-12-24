"""Who pays for a generation: the agency, or a person's own Higgsfield plan (ADR-0028, ADR-0047, ADR-0074).

The choice is explicit and made by the person whose plan it is, when they approve Gate 1 or ask for a
post. It is carried on every request and spec, and nothing ever switches it silently: a plan that
fails (not connected, token refused, out of credits, a tool that errors) stops the picture with a
plain message and the offer of the agency's account, which the person must press. Plan credits are
Higgsfield's unit, so plan usage is metered with no USD cost (ADR-0020) and a run is capped by its
number of calls instead. Switched off until the owner names the Higgsfield tool that makes a picture
(config/higgsfield_mcp.yaml, plan_generation).
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from athena import higgsfield_mcp as hf
from athena.db.tables import UsageEvent
from athena.schemas.production import PromptSpec
from athena.secrets.crypto import SecretsUnavailable
from athena.tools.fetch import FetchBlocked, FetchFailed, SafeFetcher

PLAN = "person_higgsfield"
MAX_IMAGE_BYTES = 25_000_000


def fetcher() -> SafeFetcher:
    """The guarded fetcher for a tool's picture links; a seam for tests."""
    return SafeFetcher(max_bytes=MAX_IMAGE_BYTES, timeout_s=60.0, transport=hf.transport)


class FundingUnavailable(Exception):
    """The chosen funding cannot be used; the message says why and what to do. Raised before any spend."""


class PlanFailed(Exception):
    """A call on the person's plan did not give a picture. Nothing is retried on another account."""


@dataclass(frozen=True)
class PlanStatus:
    available: bool
    note: str


def plan_status(db: Session, user_id: uuid.UUID) -> PlanStatus:
    cfg = hf.config().plan_generation
    if not cfg.enabled or not cfg.image_tool:
        return PlanStatus(
            False,
            "Making pictures on your Higgsfield plan is switched off: the owner has not yet chosen "
            "which Higgsfield tool makes a picture (config/higgsfield_mcp.yaml).",
        )
    if hf.connection(db, user_id) is None:
        return PlanStatus(False, "Connect your Higgsfield account first (Settings, Your Higgsfield account).")
    return PlanStatus(
        True, "Pictures are made on your own Higgsfield plan and spend its credits, not US dollars."
    )


def require_plan(db: Session, user_id: uuid.UUID) -> None:
    st = plan_status(db, user_id)
    if not st.available:
        raise FundingUnavailable(st.note)


def plan_prompt(spec: PromptSpec) -> str:
    """The picture's words for the person's plan, with Athena's brand constraints injected mechanically."""
    parts = [spec.subject or spec.idea, spec.scene, spec.composition, spec.lighting, spec.style, spec.mood]
    bc = spec.brand_constraints
    if bc is not None:
        if bc.palette:
            parts.append(
                "Brand colours: " + ", ".join(f"{p.name or p.role} {p.hex}" for p in bc.palette[:5]) + "."
            )
        parts += [f"Avoid: {d}" for d in bc.donts[:4]]
    parts.append("No text and no logos in the image; they are added afterwards.")
    if spec.safe_zones:
        parts.append("Keep clear: " + "; ".join(spec.safe_zones))
    return " ".join(p.strip() for p in parts if p and p.strip())[:2000]


def calls_this_run(db: Session, run_id: uuid.UUID) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(UsageEvent)
            .where(UsageEvent.run_id == run_id, UsageEvent.funding_source == PLAN)
        )
        or 0
    )


_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


def _references(db: Session, user_id: uuid.UUID, image_urls: list[str]) -> list[Any]:
    """Reference pictures in the form the tool takes: the URLs as they are, or, when the account's
    tools import media first, each URL imported and passed as {value: media id, role}."""
    cfg = hf.config().plan_generation
    if not cfg.import_tool:
        return image_urls
    out: list[Any] = []
    for url in image_urls:
        res = hf.call(db, user_id, cfg.import_tool, {"url": url, "type": "image"}, read_only=False)
        found = _UUID.search(res.text)
        if res.is_error or not found:
            raise PlanFailed(
                "Higgsfield could not take the reference picture: " + (res.text[:160] or "no id")
            )
        out.append({"value": found.group(0), "role": cfg.image_role})
    return out


def _finished(db: Session, user_id: uuid.UUID, out: hf.ToolResult) -> hf.ToolResult:
    """A picture tool may answer with a job before the picture exists: wait for it (each wait is at
    most fifteen seconds; at most eight of them), then read the result links."""
    cfg = hf.config().plan_generation
    if out.links:
        return out
    jobs = list(dict.fromkeys(_UUID.findall(out.text)))[:4]
    if not jobs:
        return out
    for _ in range(8):
        waited = hf.call(
            db,
            user_id,
            cfg.wait_tool,
            {"jobs": [{"index": i, "job_id": j} for i, j in enumerate(jobs)], "timeout_seconds": 15},
            read_only=False,
        )
        if waited.is_error or waited.links:
            return waited
        if '"all_terminal": true' in waited.text.replace("'", '"').lower():
            return waited
    raise PlanFailed("Higgsfield was still making the picture after two minutes; try again shortly.")


def generate_on_plan(
    db: Session, user_id: uuid.UUID, *, prompt: str, ratio: str, image_urls: list[str]
) -> bytes:
    """One picture from the person's own plan, as their agent. Returns the image's bytes."""
    cfg = hf.config().plan_generation
    if not cfg.enabled or not cfg.image_tool:
        raise PlanFailed("Making pictures on your Higgsfield plan is switched off.")
    arguments: dict[str, Any] = {
        **cfg.fixed,
        cfg.arguments["prompt"]: prompt,
        cfg.arguments["ratio"]: ratio,
    }
    try:
        if image_urls:
            arguments[cfg.arguments["images"]] = _references(db, user_id, image_urls)
        out = hf.call(
            db, user_id, cfg.image_tool, {cfg.wrap: arguments} if cfg.wrap else arguments, read_only=False
        )
        if not out.is_error and cfg.wait_tool:
            out = _finished(db, user_id, out)
    except (hf.ConnectError, SecretsUnavailable) as exc:
        raise PlanFailed(str(exc)) from exc
    if out.is_error or not out.links:
        raise PlanFailed(
            "Higgsfield did not return a picture: "
            + (out.text[:200] or "it gave no result")
            + " Check your plan's credits in Higgsfield."
        )
    # Tool output is untrusted (ADR-0023): every hop goes through the SSRF-guarded fetcher, which
    # refuses non-public hosts and caps the body, so a hostile link cannot probe us or fill memory.
    get = fetcher()
    for link in out.links:
        if not link.startswith("https://"):
            continue
        try:
            r = get.get(link)
        except FetchBlocked:
            continue  # a link to a private place is skipped, never followed
        except FetchFailed as exc:
            if "larger than" in str(exc):
                raise PlanFailed("The picture from Higgsfield was too large to use.") from exc
            raise PlanFailed(f"The picture could not be fetched from Higgsfield ({exc}).") from exc
        if r.status == 200 and r.final_url.startswith("https://") and r.content_type.startswith("image/"):
            return r.content
    raise PlanFailed("Higgsfield's answer had no picture link Athena could use.")
