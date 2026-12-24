"""The claims check (ADR-0024): copy may only claim what the claims register supports.

The register is what the agency can stand behind: the company's evidenced facts and verified selling
points, its products' prices, and the confirmed brief's offer and must-have lines. A price, a
percentage, a rank ("No. 1", "best"), a certification or award, or a comparison with others must
appear in it. In regulated categories (health, finance, alcohol, weight loss, education, property),
promises of outcomes ("guaranteed", "cure", "straight As") are never allowed. Deterministic: no
model decides whether a claim is true.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from typing import Any

from athena.schemas.planning import LintFinding

PRICE = re.compile(r"(?:S\$|SGD\s?|\$)\s?\d[\d,]*(?:\.\d+)?|\d[\d,]*(?:\.\d+)?\s?(?:dollars|SGD)\b", re.I)
PERCENT = re.compile(r"\d+(?:\.\d+)?\s?%")
RANK = re.compile(
    r"\b(?:no\.?\s?1|number one|#1|best|cheapest|fastest|top[- ]rated|most popular|leading)\b", re.I
)
CERT = re.compile(r"\b(?:halal|certified|accredited|award[- ]winning|organic|approved by|clinically)\b", re.I)
COMPARE = re.compile(r"\b(?:better|cheaper|faster|stronger) than\b", re.I)
OUTCOME = re.compile(
    r"\b(?:guarantee[sd]?|cures?|heals?|risk[- ]free|lose \d+\s?kg|straight a'?s|"
    r"(?:improve|raise)s? (?:your |their )?grades?|100% (?:pass|success)|returns? of \d+)\b",
    re.I,
)
REGULATED: dict[str, tuple[str, ...]] = {
    "health": ("clinic", "medical", "doctor", "dental", "aesthetic", "pharmacy", "supplement", "therapy"),
    "finance": ("loan", "insurance", "invest", "bank", "credit", "wealth", "trading"),
    "alcohol": ("alcohol", "beer", "wine", "whisky", "spirits", "bar ", "brewery"),
    "weight loss": ("weight loss", "slimming", "fat burn"),
    "education": ("tuition", "enrichment", "education", "learning centre", "school", "exam", "maths", "math"),
    "property": ("property", "real estate", "condo", "realtor", "estate agent"),
}


@dataclass
class ClaimsRegister:
    """What the agency can stand behind, as plain text, and the client's regulated category if any."""

    entries: list[str] = field(default_factory=list[str])
    regulated: str | None = None

    def supports(self, phrase: str) -> bool:
        p = _norm(phrase)
        return any(p in _norm(e) for e in self.entries)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower().replace(",", "").replace("s$", "$").replace("sgd", "$")).strip()


def _number(phrase: str) -> str:
    return re.sub(r"[^\d.]", "", phrase).rstrip(".")


def regulated_category(text: str) -> str | None:
    t = f" {text.lower()} "
    for label, words in REGULATED.items():
        if any(w in t for w in words):
            return label
    return None


def check_claims(text: str, register: ClaimsRegister) -> list[LintFinding]:
    """Every claim in ``text`` that the register does not support, as a lint finding."""
    found: list[LintFinding] = []
    numbers = {_number(e) for e in register.entries for e in PRICE.findall(e) + PERCENT.findall(e)}
    numbers |= {n for e in register.entries for n in re.findall(r"\d+(?:\.\d+)?", e)}
    for m in [*PRICE.findall(text), *PERCENT.findall(text)]:
        if _number(m) not in numbers:
            found.append(
                LintFinding(
                    rule="claim",
                    detail=f"“{m.strip()}” is not in the brief, the offer or the brand library's facts.",
                )
            )
    for rx, what in ((RANK, "a ranking"), (CERT, "a certification or award"), (COMPARE, "a comparison")):
        for m in rx.findall(text):
            if not register.supports(m):
                found.append(
                    LintFinding(
                        rule="claim",
                        detail=f"“{m}” is {what} the brand library does not back up; "
                        "remove it or add the fact.",
                    )
                )
    if register.regulated:
        for m in OUTCOME.findall(text):
            found.append(
                LintFinding(
                    rule="claim",
                    detail=f"“{m}” promises an outcome, which {register.regulated} advertising may not do.",
                )
            )
    seen: set[str] = set()
    return [f for f in found if not (f.detail in seen or seen.add(f.detail))]  # type: ignore[func-returns-value]


def build_register(
    profile: Any | None, offerings: list[Any], *, offer: str | None = None, mandatory: list[str] | None = None
) -> ClaimsRegister:
    entries: list[str] = []
    text = ""
    if profile is not None:
        entries += [f"{f.label}: {f.value}" for f in profile.facts if f.verified]
        entries += [u.text for u in profile.usps if u.verified]
        text += f"{profile.name} {profile.description} "
    for o in offerings:
        entries.append(f"{o.name}" + (f" {o.price}" if getattr(o, "price", None) else ""))
        entries += [b for b in getattr(o, "benefits", [])]
        text += f"{o.name} {getattr(o, 'category', '') or ''} {o.description} "
    if offer:
        entries.append(offer)
    entries += mandatory or []
    return ClaimsRegister(entries=[e for e in entries if e], regulated=regulated_category(text))


def register_for(
    session: Any, workspace_id: uuid.UUID | None, *, offer: str | None, mandatory: list[str]
) -> ClaimsRegister:
    """The client's claims register from its confirmed brand library and the campaign's brief."""
    from athena.db.tables import Artifact, BrandLibrary
    from athena.schemas.brand import CompanyProfile, OfferingKit

    row = session.get(BrandLibrary, workspace_id) if workspace_id else None
    if row is None:
        return build_register(None, [], offer=offer, mandatory=mandatory)
    profile = CompanyProfile.model_validate(session.get_one(Artifact, row.company_profile_id).body)
    offerings = [
        OfferingKit.model_validate(session.get_one(Artifact, uuid.UUID(i)).body) for i in row.offering_ids
    ]
    return build_register(profile, offerings, offer=offer, mandatory=mandatory)
