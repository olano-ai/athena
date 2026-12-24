"""The claims check (ADR-0024): only what the claims register supports, stricter when regulated."""

from __future__ import annotations

from athena.copywriting.claims import build_register, check_claims, regulated_category
from athena.copywriting.lint import lint_copy
from athena.schemas.brand import CompanyProfile, Evidenced, Fact, OfferingKit
from athena.schemas.planning import PlacementCopy


def _bakery() -> tuple[CompanyProfile, list[OfferingKit]]:
    profile = CompanyProfile(
        name="Tiong Bahru Bakery",
        description="A bakery in Tiong Bahru, Singapore, baking croissants and Kouign Amann daily.",
        facts=[Fact(label="Award", value="Award-winning croissant, Singapore Tatler 2024")],
        usps=[Evidenced(text="Butter laminated 27 layers")],
    )
    kouign = OfferingKit.model_validate(
        {
            "kind": "product",
            "name": "Kouign Amann",
            "description": "Caramelised butter pastry",
            "price": "$4.20",
        }
    )
    return profile, [kouign]


def test_supported_claims_pass_and_unsupported_ones_are_named() -> None:
    profile, offerings = _bakery()
    reg = build_register(profile, offerings, offer="Buy 3 Crombolonis, get a Kouign Amann free", mandatory=[])
    assert reg.regulated is None
    assert check_claims("Kouign Amann, $4.20. 27 layers, award-winning.", reg) == []
    found = [f.detail for f in check_claims("Now $3.50 and 20% off: the best croissant in Singapore!", reg)]
    assert len(found) == 3 and "“$3.50”" in found[0] and "“20%”" in found[1] and "“best”" in found[2]
    assert check_claims("Better than the rest.", reg)[0].detail.startswith("“Better than”")


def test_regulated_categories_never_promise_outcomes() -> None:
    assert (
        regulated_category("Seriously Addictive Mathematics: maths enrichment for ages 4 to 12")
        == "education"
    )
    assert regulated_category("GoodCool Aircon servicing and repair") is None
    assert regulated_category("Aesthetic clinic offering facials") == "health"
    tutor = CompanyProfile(name="SAM", description="Maths enrichment centre for primary school children.")
    reg = build_register(tutor, [], offer=None, mandatory=[])
    assert reg.regulated == "education"
    found = [f.detail for f in check_claims("Guaranteed to improve their grades this term.", reg)]
    assert [d.split("”")[0] for d in found] == ["“Guaranteed", "“improve their grades"]
    assert all("education advertising may not" in d for d in found)
    # The same words from an unregulated client are not outcome promises.
    assert check_claims("Guaranteed fresh daily.", build_register(None, [], offer=None, mandatory=[])) == []


def test_lint_reports_claims_per_placement() -> None:
    profile, offerings = _bakery()
    reg = build_register(profile, offerings, offer=None, mandatory=[])
    _fixed, findings = lint_copy(
        [PlacementCopy(placement="instagram_feed", caption="Only $2 today, the No. 1 croissant.")],
        mandatory=[],
        avoid=[],
        claims=reg,
    )
    claims = [f.detail for f in findings if f.rule == "claim"]
    assert len(claims) == 2 and all(c.startswith("instagram_feed: ") for c in claims)
    _fixed, none = lint_copy(
        [PlacementCopy(placement="instagram_feed", caption="$2")], mandatory=[], avoid=[]
    )
    assert none == []  # without a register (older callers), nothing is checked
