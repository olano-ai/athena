"""The vision critic (ADR-0014 check 6): a V-tier model scores the finished post against the brief.

Never the generator's own family (ADR-0006, ADR-0047): the V route is filtered to models of another
family before the call. Generated plates get the full rubric; supplied photos only brand adherence
and integration (ADR-0037). The critic runs after the deterministic checks pass, to save its cost,
and a critic that cannot run never stops a post: the check says why it did not run.
"""

from __future__ import annotations

import io
from dataclasses import dataclass

from PIL import Image

from athena.generation import generation_config
from athena.llm import call_structured, quote_untrusted
from athena.llm.gateway import Meter
from athena.llm.routing import Route, Routing, get_routing, models_file
from athena.prompts.registry import get_prompt
from athena.schemas.production import CriticReport, Defect, DefectCode, FixHint, PromptSpec, QACheck

CRITERIA_TEXT = {
    "brand_adherence": "`brand_adherence`: does it look like this brand (palette, visual style, mood)?",
    "concept_fidelity": "`concept_fidelity`: does the picture show the idea it was asked for?",
    "ai_look": "`ai_look`: free of AI tells (waxy skin, warped hands or eyes, melted objects, "
    "nonsense micro-text, over-smoothing, generic stock look)? 5 means none.",
    "pseudo_logo": "`pseudo_logo`: free of invented logos, wordmarks or fake brand marks in the picture? "
    "5 means none.",
    "integration": "`integration`: do the headline, button and logo sit well on the picture, readable "
    "and not covering the subject?",
}
GENERATED = ("brand_adherence", "concept_fidelity", "ai_look", "pseudo_logo", "integration")
SUPPLIED = ("brand_adherence", "integration")
CODES_GENERATED = (
    "ai_look",
    "anatomy",
    "pseudo_logo",
    "off_concept",
    "product_drift",
    "text_mismatch",
    "safety",
)
CODES_SUPPLIED = ("safety",)
HINT: dict[str, FixHint] = {
    "ai_look": "spec_patch",
    "anatomy": "spec_patch",
    "pseudo_logo": "spec_patch",
    "off_concept": "spec_patch",
    "product_drift": "spec_patch",
    "text_mismatch": "spec_patch",
    "safety": "escalate",
}
# A low score on a criterion is itself a defect, when the critic did not already name one.
LOW_SCORE_CODE: dict[str, DefectCode] = {
    "brand_adherence": "off_palette",
    "concept_fidelity": "off_concept",
    "ai_look": "ai_look",
    "pseudo_logo": "pseudo_logo",
    "integration": "cluttered_safe_zone",
}


def critic_routing(generator_family: str | None) -> Routing | None:
    """The V route without the generator's family; None when nothing is left."""
    route = get_routing().route("qa.critic", "V")
    allowed = [m for m in route.models if not generator_family or m.family != generator_family]
    if not allowed:
        return None
    return Routing(tiers={"V": Route(primary=allowed[0], fallbacks=allowed[1:])})


def family_of(provider: str, model_id: str) -> str | None:
    m = models_file().by_ref().get(f"{provider}/{model_id}")
    return m.family if m else None


def shrink(data: bytes, *, side: int = 1024) -> tuple[bytes, str]:
    """A JPEG no larger than ``side`` on its long edge: enough to judge, cheaper to send."""
    with Image.open(io.BytesIO(data)) as im:
        img = im.convert("RGB")
        img.thumbnail((side, side))
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=85)
        return buf.getvalue(), "image/jpeg"


@dataclass(frozen=True)
class Critique:
    check: QACheck
    defects: list[Defect]
    report: CriticReport | None


def critique(
    spec: PromptSpec,
    asset_png: bytes,
    references: list[tuple[bytes, str]],
    *,
    client: str,
    generator_family: str | None,
    meter: Meter,
) -> Critique:
    generated = spec.media_source == "generated"
    criteria = GENERATED if generated else SUPPLIED
    codes = CODES_GENERATED if generated else CODES_SUPPLIED
    routing = critic_routing(generator_family)
    if routing is None:
        note = (
            f"Not run: every image-checking model is from the {generator_family} family "
            "that made the picture."
        )
        return Critique(QACheck(name="vision_rubric", passed=True, advisory=True, detail=note), [], None)
    brand = spec.brand_constraints
    material = [f"Idea: {spec.idea}" if spec.idea else "A post made from the client's own photo."]
    if brand is not None:
        if brand.palette:
            material.append("Palette: " + ", ".join(f"{c.name or c.role} {c.hex}" for c in brand.palette))
        if brand.visual_style:
            material.append(f"Visual style: {brand.visual_style}")
        if brand.donts:
            material.append("The brand avoids: " + "; ".join(brand.donts))
    else:
        material.append(f"Brand colours: primary {spec.brand.primary}, accent {spec.brand.accent}")
    text = spec.text_layers
    user = (
        f"Format {spec.aspect_ratio}, template {spec.template_family}. "
        f"Placed text: headline “{text.headline}”"
        + (f", button “{text.cta}”" if text.cta else "")
        + ".\n"
        + quote_untrusted("\n".join(material), source="brief and brand library")
        + f"\n\n{1 + len(references)} image(s) attached."
    )
    images = [shrink(asset_png), *[shrink(d, side=768) for d, _ in references[:2]]]
    plate_note = (
        "The picture under the text was generated by an image model."
        if generated
        else "The picture under the text is the client's own photo; judge only the brand fit and the layout."
    )
    cfg = generation_config().qa
    try:
        result = call_structured(
            CriticReport,
            step="qa.critic",
            prompt=get_prompt("qa.critic"),
            system_values={
                "client": client,
                "plate_note": plate_note,
                "criteria": "\n".join(f"- {CRITERIA_TEXT[c]}" for c in criteria),
                "codes": ", ".join(codes),
            },
            user=user,
            meter=meter,
            max_output_tokens=1200,
            routing=routing,
            images=images,
        )
    except Exception as exc:  # noqa: BLE001 - the critic is advice; it never stops a post by failing
        note = f"Not run: {str(exc)[:200]}"
        return Critique(QACheck(name="vision_rubric", passed=True, advisory=True, detail=note), [], None)
    report = result.value
    scores = {s.criterion: s for s in report.scores if s.criterion in criteria}
    defects: list[Defect] = [
        Defect(
            code=d.code,
            # ADR-0024: a safety finding always needs a person; the model may not call it minor.
            severity="major" if d.code == "safety" and d.severity == "minor" else d.severity,
            evidence=d.evidence,
            fix_hint=HINT[d.code],
        )
        for d in report.defects
        if d.code in codes
    ]
    named = {d.code for d in defects}
    for c, s in scores.items():
        code = LOW_SCORE_CODE[c]
        if s.score < cfg.critic_min and code not in named:
            defects.append(
                Defect(code=code, severity="major", evidence=f"{c} {s.score}/5: {s.evidence}"[:300])
            )  # type: ignore[arg-type]
            named.add(code)
    mean = round(sum(s.score for s in scores.values()) / len(scores), 2) if scores else None
    low = [c for c, s in scores.items() if s.score < cfg.critic_min]
    passed = bool(scores) and not low and (mean or 0) >= cfg.critic_mean
    passed = passed and not any(d.severity in ("major", "blocker") for d in defects)
    detail = (
        f"{result.model.label or result.model.model_id}: "
        + ", ".join(f"{c.replace('_', ' ')} {s.score}/5" for c, s in scores.items())
        + (f" (mean {mean})" if mean is not None else "")
        + (f". {report.summary}" if report.summary else "")
    )
    check = QACheck(
        name="vision_rubric",
        passed=passed,
        advisory=not generated,  # a client's own photo is never regenerated; the scores are advice
        score=mean,
        detail=detail[:600],
    )
    return Critique(check, defects, report)
