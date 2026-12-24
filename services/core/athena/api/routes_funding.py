"""The funding choice for campaign production (ADR-0028, ADR-0047, ADR-0074).

``GET /campaigns/{id}/funding`` shows, before Gate 1 is approved, what each way of paying would
spend: the agency's account in US dollars, or the person's own Higgsfield plan in its own credits
(counted in calls, never converted to dollars). ``POST /items/{id}/funding`` is the one way a picture
that stopped on a plan can continue on the agency's account: the person presses it, with the price
in view. Athena never switches by itself.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from athena import funding
from athena.api.deps import DbSession, SignedIn, actor_label
from athena.api.plan_view import concept_estimate_usd
from athena.api.routes_assets import EditResult, _edit_cost_usd, _item, _new_version  # pyright: ignore[reportPrivateUsage]
from athena.api.routes_gates import _campaign, _rows  # pyright: ignore[reportPrivateUsage]
from athena.schemas.planning import Concept

router = APIRouter(prefix="/api", tags=["funding"])


class FundingOption(BaseModel):
    source: Literal["agency", "person_higgsfield"]
    label: str
    available: bool
    note: str
    estimate_usd: float | None = Field(default=None, description="US dollars; none for a plan.")
    calls: int = Field(default=0, description="Pictures to be made on this account.")
    unit: str = ""


class FundingOptions(BaseModel):
    options: list[FundingOption]


class SwitchIn(BaseModel):
    confirm: bool = Field(description="They saw the price and chose the agency's account.")


def _generated_pictures(db: DbSession, campaign_id: str) -> tuple[int, float]:
    c, _ws = _campaign(db, campaign_id)
    if c.run_id is None:
        return 0, 0.0
    from athena.api.routes_gates import latest_concepts  # pyright: ignore[reportPrivateUsage]

    concepts: list[Concept] = latest_concepts(_rows(db, c.run_id, "Concept"))
    calls = sum(sum(1 for f in k.frames if f.media == "generate") * len(k.ratios) for k in concepts)
    return calls, sum(concept_estimate_usd(k) for k in concepts)


@router.get("/campaigns/{campaign_id}/funding", response_model=FundingOptions)
def funding_options(campaign_id: str, db: DbSession, who: SignedIn) -> FundingOptions:
    calls, usd = _generated_pictures(db, campaign_id)
    plan = funding.plan_status(db, who[0].id)
    return FundingOptions(
        options=[
            FundingOption(
                source="agency",
                label="The agency's account",
                available=True,
                note="Pictures are paid in US dollars from the agency's provider accounts, within budgets.",
                estimate_usd=round(usd, 2),
                calls=calls,
                unit="US dollars",
            ),
            FundingOption(
                source="person_higgsfield",
                label="My Higgsfield plan",
                available=plan.available,
                note=plan.note,
                estimate_usd=None,
                calls=calls,
                unit="Higgsfield credits on your own plan (Higgsfield's unit, not US dollars)",
            ),
        ]
    )


@router.get("/me/funding", response_model=FundingOptions)
def my_funding(db: DbSession, who: SignedIn) -> FundingOptions:
    """The same choice for a post made outside a campaign: no estimate, only what each account is."""
    plan = funding.plan_status(db, who[0].id)
    return FundingOptions(
        options=[
            FundingOption(
                source="agency",
                label="The agency's account",
                available=True,
                note="Paid in US dollars from the agency's provider accounts, within budgets.",
                unit="US dollars",
            ),
            FundingOption(
                source="person_higgsfield",
                label="My Higgsfield plan",
                available=plan.available,
                note=plan.note,
                unit="Higgsfield credits on your own plan (Higgsfield's unit, not US dollars)",
            ),
        ]
    )


@router.post("/items/{work_item_id}/funding", response_model=EditResult, status_code=status.HTTP_202_ACCEPTED)
def continue_on_agency(work_item_id: str, body: SwitchIn, db: DbSession, who: SignedIn) -> EditResult:
    """A picture that stopped on someone's Higgsfield plan continues on the agency's account, because
    the person pressed it (ADR-0028: never silently)."""
    wi, run, ws, req = _item(db, work_item_id)
    if wi.state not in ("needs_attention", "blocked") or req.funding_source != "person_higgsfield":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Only a picture that stopped on a Higgsfield plan can continue this way.",
        )
    from sqlalchemy import select

    from athena.db.tables import Artifact

    later = db.scalars(select(Artifact).where(Artifact.run_id == run.id, Artifact.kind == "PostRequest"))
    if any(a.body.get("supersedes") == str(wi.id) for a in later):
        raise HTTPException(
            status.HTTP_409_CONFLICT, "This picture was already continued as a newer version."
        )
    if not body.confirm:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Confirm that this picture continues on the agency's account "
            f"(about US${_edit_cost_usd(db):.2f}).",
        )
    new = req.model_copy(
        update={
            "funding_source": "agency",
            "funding_user_id": None,
            "version": req.version + 1,
            "supersedes": str(wi.id),
        }
    )
    return _new_version(
        db, run, ws, req, wi, new, actor_label(who), "Continued on the agency's account (chosen by a person)"
    )
