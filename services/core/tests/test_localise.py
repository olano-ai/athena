"""Multilingual copy (ADR-0041): adapt, lint, back-check, one repair; script-aware compositing."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from athena.copywriting.localise import localise
from athena.locales import locale, locales
from athena.renderers.compose import bind, families
from athena.schemas.planning import (
    BackCheck,
    CampaignStrategy,
    Concept,
    FrameBrief,
    LocalisedDraft,
    PlacementCopy,
    PostCopy,
)
from athena.schemas.production import BrandTokens, TextLayers


@dataclass
class Out:
    value: Any


def _concept() -> Concept:
    return Concept(
        id="k1",
        slot_id="s1",
        hook="Three Crombolonis, one on us",
        angle="Offer",
        format="carousel",
        frames=[
            FrameBrief(headline="Buy 3 Crombolonis", visual_note="x"),
            FrameBrief(headline="Kouign Amann on us", visual_note="y"),
        ],
        template_family="bottom-scrim",
        date="2026-12-01",
        channel="instagram_feed",
        ratios=["4:5"],
    )


def _strategy() -> CampaignStrategy:
    return CampaignStrategy.model_validate(
        {
            "name": "Crombolonis",
            "proposition": "Layers you can hear",
            "audience": "Regulars",
            "tone": "Warm",
            "offer": "Buy 3, get a Kouign Amann free",
            "mandatory": ["@tiongbahrubakery"],
            "avoid": [],
            "pillars": [],
            "kpis": [],
            "channels": [],
            "big_idea": "Layers",
            "visual_direction": "Close, warm",
        }
    )


def test_a_back_check_that_finds_an_added_fact_gets_one_repair() -> None:
    calls: list[str] = []
    draft = LocalisedDraft(
        frames=[{"headline": "买三个"}],  # type: ignore[list-item]  # a frame dropped: kept in English
        placements=[PlacementCopy(placement="instagram_feed", caption="买三个送一个 @tiongbahrubakery")],
    )

    def fake(model: type, *, step: str, user: str, **_: Any) -> Out:
        calls.append(step)
        if model is LocalisedDraft:
            assert "Problems with the earlier attempt" in user if calls.count("copy.localise") == 2 else True
            return Out(draft)
        first = calls.count("copy.backcheck") == 1
        return Out(BackCheck(back_translation="Buy three", added=["10% off"] if first else []))

    copy = PostCopy(concept_id="k1", placements=[PlacementCopy(placement="instagram_feed", caption="Buy 3")])
    out = localise(
        _concept(), copy, _strategy(), "warm", "zh", client="TBB", meter=lambda *a: None, call=fake
    )
    assert calls == ["copy.localise", "copy.backcheck", "copy.localise", "copy.backcheck"]
    assert out.repaired and out.back_check.added == [] and out.language == "zh"
    assert [f.headline for f in out.frames] == ["买三个", "Kouign Amann on us"]
    assert out.lint == [] and out.reviewed_locale is False


def test_locales_and_script_fonts() -> None:
    assert set(locales()) == {"en", "zh", "ms", "ta"}
    assert locale("zh").fonts == ["Noto Sans SC"] and locale("ta").fonts == ["Noto Sans Tamil"]
    assert locale("xx").tag == "en-SG"  # unknown falls back to English
    fam = families()["bottom-scrim"]
    zh = bind(
        fam,
        "4:5",
        TextLayers(headline="买三个送一个"),
        BrandTokens(heading_font="Lora"),
        "data:,",
        None,
        "zh",
    )
    assert '<html lang="zh-SG">' in zh.html and "family=Noto+Sans+SC" in zh.html
    assert "--font-heading:'Lora','Noto Sans SC'" in zh.html
    en = bind(fam, "4:5", TextLayers(headline="Buy 3"), BrandTokens(heading_font="Lora"), "data:,", None)
    assert '<html lang="en-SG">' in en.html and "Noto" not in en.html
