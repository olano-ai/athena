"""competitor.ads: what each competitor's ads say, from the ad libraries (ADR-0010).

Plain code, no model. Each competitor is asked of every library that is on: the manual one (ads staff
pasted) always, and Meta's official Ad Library API only when its key is set. A library that is off, or
that holds nothing for a competitor, leaves a report saying so, because the brief must say when there
is no ad data instead of inventing patterns. Calls are metered even when free (ADR-0020), and ad text
stays untrusted data (ADR-0023). Nothing here fails the run: a library that errors is a report.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from athena import ad_library
from athena.ad_library import MAX_ADS, AdLibraryError, MetaAdLibrary
from athena.artifacts import NewArtifact
from athena.orchestration.steps import StepContext, StepOutput, step
from athena.schemas.brand import AdSourceReport, CompetitorAds

log = logging.getLogger(__name__)


@step("competitor.ads", on_success="ads_read", timeout_s=600)
def ads_step(ctx: StepContext) -> StepOutput:
    from athena.steps.social import run_competitors

    wanted = run_competitors(ctx)  # ADR-0075: the client's, and the campaign's for a campaign read
    out = CompetitorAds(checked_at=datetime.now(UTC).date().isoformat())
    if not wanted:
        ctx.tally(0, "No competitors listed: skipped").save()
        return StepOutput([NewArtifact(kind="CompetitorAds", body=out.model_dump(mode="json"))])
    with ctx.sessions() as s:
        libraries, off = ad_library.libraries(s)
    for why in off:
        out.reports.append(AdSourceReport(source="meta_official", status="off", note=why))
    tally = ctx.tally(len(wanted) * len(libraries), f"Looking for {len(wanted)} competitors' ads")
    calls = 0
    for who in wanted:
        for lib in libraries:
            try:
                found = lib.search(who)
            except AdLibraryError as exc:
                out.reports.append(
                    AdSourceReport(source=lib.name, competitor=who.name, status="failed", note=str(exc)[:500])
                )
                tally.tick(f"{who.name}: {lib.name.replace('_', ' ')} could not be read")
                continue
            if isinstance(lib, MetaAdLibrary):
                calls += found.calls
                ctx.meter(  # free, and still recorded (ADR-0020)
                    call_key=ctx.call_key(f"ad_library:{who.name}:{calls}"),
                    provider="meta",
                    endpoint="ad_library_read",
                    units=max(found.calls, 1),
                    unit_type="calls",
                    cost_usd_micros=0,
                    funding_source="agency",
                )
            out.ads.extend(found.ads)
            out.reports.append(
                AdSourceReport(
                    source=lib.name,
                    competitor=who.name,
                    status="read" if found.ads else "empty",
                    note=found.note[:500],
                )
            )
            tally.tick(f"{who.name}: {found.note}"[:200])
    out.ads = out.ads[: MAX_ADS * max(len(wanted), 1)]
    for n, ad in enumerate(out.ads, start=1):
        ad.ad_id = f"d{n}"
    return StepOutput([NewArtifact(kind="CompetitorAds", body=out.model_dump(mode="json"))])
