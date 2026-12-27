"""Campaign planning to Gate 1 (ADR-0029, ADR-0039, ADR-0015): directions, the strategy pick, strategy,
calendar with Singapore moments, concepts that prefer the client's photos, and linted post copy."""

import csv
import json
import uuid
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient

from athena.api import routes_gates, routes_plan
from athena.config import get_settings
from athena.copywriting.lint import lint_copy, must_haves
from athena.llm.providers import PROVIDERS, Completion, CompletionRequest, register_provider
from athena.orchestration import runner
from athena.schemas.brief import Brief
from athena.schemas.planning import PlacementCopy
from athena.steps.planning import lens_failure_message, plan_slots, planning_config
from athena.tools import image_gen
from tests.test_clients import _new, client  # noqa: F401  (fixture)
from tests.test_production import _photo, _upload

DIRECTION = {
    "lens": "product_hero",
    "name": "Layers up close",
    "big_idea": "Every Cromboloni is 27 layers of patience.",
    "tone": "Warm, crafted",
    "visual_direction": "Macro shots of laminated layers in morning light",
    "sample_headlines": ["Three Crombolonis, one free Kouign Amann"],
    "why_it_fits": "The brief wants the product seen.",
    "emotion": "warmth",
    "message": "Good pastry takes patience.",
}
STRATEGY = {
    "audience": "Pastry lovers in Singapore",
    "proposition": "Buy 3 Crombolonis and the Kouign Amann is on us.",
    "big_idea": "Layers up close",
    "tone": "Warm",
    "visual_direction": "Close, golden",
    "channels": [{"channel": "instagram_feed", "role": "Discovery"}],
    "pillars": ["product", "offer"],
}


ALIGNMENT = {
    "positioning": "The neighbourhood bakery that still laminates by hand.",
    "brand_traits": ["warm", "unhurried", "proud of the craft"],
    "audience": {
        "who": "Tiong Bahru regulars and weekend visitors",
        "cares_about": ["fresh bakes"],
        "where_they_scroll": ["Instagram, mornings"],
    },
    "emotions": ["warmth", "fear of missing out"],
    "avoid_emotions": ["guilt"],
    "think": "The best morning starts at the bakery.",
    "do": "Come in before the trays run out.",
    "stand_apart": "",
}


def confirm_alignment(c: TestClient, campaign_id: str, **edit: object) -> dict:  # type: ignore[type-arg]
    """ADR-0062: the team confirms the alignment (optionally edited); the directions follow."""
    body = {"alignment": {**ALIGNMENT, **edit}} if edit else {}
    r = c.post(f"/api/campaigns/{campaign_id}/alignment", json=body)
    assert r.status_code == 200, r.text
    return r.json()


@dataclass
class ByPrompt:
    """A fake model that answers by which prompt is asking, so parallel calls stay deterministic."""

    photo_id: str = ""
    requests: list[CompletionRequest] = field(default_factory=list[CompletionRequest])
    bad_copy_first: bool = True
    feel_risks: list[dict[str, str]] = field(default_factory=list[dict[str, str]])
    film: bool = False  # ADR-0061: every frame is one the client films

    def complete(self, request: CompletionRequest) -> Completion:
        self.requests.append(request)
        s, u = request.system, request.messages[0].content
        if "Before anyone writes creative directions" in s:
            body: object = ALIGNMENT
        elif "against the feelings the team agreed to avoid" in s:
            body = {"risks": self.feel_risks}
        elif "proposing one campaign direction" in s:
            body = DIRECTION
        elif "head of strategy" in s:
            body = {
                "directions": [
                    DIRECTION,
                    {**DIRECTION, "name": "Neighbourhood mornings", "lens": "community"},
                ],
                "note": "Product vs place.",
            }
        elif "You write the campaign strategy" in s:
            body = STRATEGY
        elif "assign a theme" in s:
            ids = [line.split(":")[0] for line in u.splitlines() if line.startswith("s") and ":" in line]
            body = {"themes": [{"slot_id": i, "theme": f"Theme for {i}", "pillar": "product"} for i in ids]}
        elif "You plan social media posts" in s:
            ids = [line.split(":")[0] for line in u.splitlines() if line.startswith("s") and ": 20" in line]
            body = {
                "concepts": [
                    {
                        "slot_id": i,
                        "hook": "27 layers — and a free one",
                        "angle": "Show the layers, then the offer.",
                        "format": "carousel" if n == 0 else "single_image",
                        "frames": [
                            {
                                "role": "cover",
                                "headline": "Three Crombolonis",
                                "visual_note": "The client's photo",
                                "media": "film" if self.film else "photo",
                                "photo_id": self.photo_id,
                            },
                            {
                                "role": "offer",
                                "headline": "Kouign Amann on us",
                                "visual_note": "A Kouign Amann on marble",
                                "media": "film" if self.film else "photo",
                                "photo_id": "not-a-real-id",
                            },
                        ],
                        "template_family": "brand-panel" if n == 0 else "nope",
                        "cta": "Visit us",
                    }
                    for n, i in enumerate(ids)
                ]
            }
        elif "You fix the captions" in s:
            body = {
                "placements": [
                    {
                        "placement": p,
                        "caption": "Three Crombolonis, a free Kouign Amann. "
                        "While stocks last. @tiongbahrubakery",
                        "hashtags": ["tiongbahrubakery"],
                        "alt_text": "Pastries",
                    }
                    for p in self._placements(u)
                ]
            }
        elif "You write the captions" in s:
            caption = (
                "Indulge in layers! So good!"
                if self.bad_copy_first
                else "Three Crombolonis. While stocks last. @tiongbahrubakery"
            )
            body = {
                "placements": [
                    {"placement": p, "caption": caption, "hashtags": ["#croissant"], "alt_text": "Pastries"}
                    for p in self._placements(u)
                ]
            }
        elif "art director" in s:
            body = {
                "subject": "A Kouign Amann on marble",
                "composition": "Upper two thirds",
                "style": "Editorial photo",
            }
        elif "senior designer" in s:
            crit = ["brand_adherence", "concept_fidelity", "ai_look", "pseudo_logo", "integration"]
            body = {
                "scores": [{"criterion": c, "score": 4, "evidence": "Fine."} for c in crit],
                "defects": [],
            }
        elif "You read a client's feedback" in s:
            ids = [line[2:].split(":")[0] for line in u.splitlines() if line.startswith("- ")]
            body = {
                "items": [
                    {
                        "concept_id": ids[0],
                        "decision": "approve",
                        "quote": "Love the layers one",
                        "summary": "Happy",
                    },
                    {
                        "concept_id": ids[1],
                        "decision": "request_changes",
                        "quote": "make it brighter",
                        "summary": "Brighter",
                    },
                    {"concept_id": "made-up", "decision": "approve", "quote": "x"},
                ],
                "unmatched": ["See you Friday"],
            }
        elif "You plan follow-up web searches" in s:
            body = {"queries": ["croissant bakery Singapore offers"]}
        elif "You write the research brief" in s:
            body = {
                "market_snapshot": "Laminated pastry is crowded in Tiong Bahru.",
                "competitors": [
                    {
                        "name": "Other Bakery",
                        "positioning": "Sourdough",
                        "offers": "1-for-1",
                        "source_ids": ["S1"],
                    }
                ],
                "audience_language": [{"text": "flaky layers", "source_ids": ["S2"]}],
                "trends": [{"text": "Cromboloni queues", "source_ids": ["S99"]}],
                "risks": ["Do not claim best in Singapore"],
                "angles": [
                    {
                        "insight": "Queues as social proof",
                        "why_now": "Weekend crowds",
                        "source_ids": ["S1", "S2"],
                    },
                    {"insight": "Unsupported idea", "source_ids": []},
                ],
            }
        elif "You adapt a social media post" in s:
            body = {
                "frames": [{"headline": "买三个送一个"}, {"headline": "免费送 Kouign Amann"}],
                "placements": [
                    {
                        "placement": pl,
                        "caption": "买三个可颂卷，送一个 Kouign Amann。售完即止。@tiongbahrubakery",
                        "hashtags": ["#tiongbahru"],
                    }
                    for pl in ("instagram_feed", "facebook_feed")
                ],
            }
        elif "You check an adapted" in s:
            first = not any("You check an adapted" in r.system for r in self.requests[:-1])
            body = {
                "back_translation": "Buy three, get one free.",
                "added": ["a 10% discount"] if first else [],
                "missing": [],
            }
        elif "You revise one planned" in s:
            body = {
                "slot_id": "s02",
                "hook": "Revised: the queue at 8am",
                "angle": "As asked.",
                "format": "single_image",
                "frames": [
                    {
                        "role": "cover",
                        "headline": "The 8am queue",
                        "visual_note": "x",
                        "media": "photo",
                        "photo_id": self.photo_id,
                    }
                ],
                "template_family": "framed",
            }
        else:
            raise AssertionError(f"unexpected prompt: {s[:80]}")
        text = json.dumps(body)
        return Completion(text, len(s + u) // 4, len(text) // 4)

    @staticmethod
    def _placements(u: str) -> list[str]:
        for line in u.splitlines():
            if line.startswith("Placements:"):
                return [p.strip() for p in line.split(":", 1)[1].split(",")]
        return ["instagram_feed", "facebook_feed"]


@pytest.fixture
def planner(monkeypatch: pytest.MonkeyPatch) -> Iterator[ByPrompt]:
    def run_now(ids: Iterable[uuid.UUID]) -> None:
        for i in list(ids):
            run_now(runner.execute(i, worker_id="test").enqueue)

    monkeypatch.setattr(routes_plan, "enqueue", run_now)
    monkeypatch.setattr(routes_gates, "enqueue", run_now)
    monkeypatch.setenv("ATHENA_GOOGLE_AI_API_KEY", "google-test-key")
    saved_images = dict(image_gen.IMAGE_PROVIDERS)
    image_gen.register_image_provider("google_ai", image_gen.FakeImageProvider(output_tokens=1120))
    image_gen.register_image_provider("openai", image_gen.FakeImageProvider(output_tokens=823))
    saved = dict(PROVIDERS)
    fake = ByPrompt()
    for name in ("anthropic", "openai", "openai_codex", "google_ai"):
        register_provider(name, fake)  # type: ignore[arg-type]
    yield fake
    PROVIDERS.clear()
    PROVIDERS.update(saved)
    image_gen.IMAGE_PROVIDERS.clear()
    image_gen.IMAGE_PROVIDERS.update(saved_images)


BRIEF = {
    "campaign_name": {"value": "Crombolonis and Kouign Amann"},
    "objective": {"value": "Sell more Crombolonis in December"},
    "offer": {"value": "Buy 3 Crombolonis, get a FREE Kouign Amann"},
    "mandatory": [{"value": 'Include "While stocks last" and @tiongbahrubakery'}],
    "avoid": [{"value": "cheap"}],
    "dates": [{"label": "Starts", "date": "2026-12-01"}, {"label": "Ends", "date": "2026-12-14"}],
    "channels": [{"channel": "instagram_feed"}, {"channel": "facebook_feed"}, {"channel": "tiktok"}],
    "languages": ["en"],
}


def _briefed(c: TestClient, name: str) -> tuple[dict, dict]:  # type: ignore[type-arg]
    from athena.db.engine import get_sessionmaker
    from athena.db.tables import Campaign

    k = _new(c, name)
    with get_sessionmaker().begin() as s:
        camp = Campaign(
            workspace_id=uuid.UUID(k["id"]), name="Draft", status="brief_draft", created_by="test"
        )
        s.add(camp)
        s.flush()
        cid = str(camp.id)
    r = c.put(f"/api/campaigns/{cid}/brief", json={"name": "Crombolonis", "brief": BRIEF})
    assert r.status_code == 200, r.text
    return k, r.json()


def _qa(item_id: str) -> object:
    from sqlalchemy import select

    from athena.db.engine import get_sessionmaker
    from athena.db.tables import Artifact, Provenance, StepRun

    with get_sessionmaker()() as s:
        a = s.scalars(
            select(Artifact)
            .join(Provenance, Provenance.artifact_id == Artifact.artifact_id)
            .join(StepRun, StepRun.id == Provenance.step_run_id)
            .where(StepRun.work_item_id == uuid.UUID(item_id), Artifact.kind == "QAReport")
        ).first()
        if a is None:
            return None
        failed = [
            (c["name"], c.get("detail"))
            for c in a.body["checks"]
            if not c["passed"] and not c.get("advisory")
        ]
        return failed, [d["code"] for d in a.body.get("defects", [])]


def _errors(run_id: str) -> list[object]:
    from sqlalchemy import select

    from athena.db.engine import get_sessionmaker
    from athena.db.tables import StepRun

    with get_sessionmaker()() as s:
        rows = s.scalars(
            select(StepRun).where(StepRun.run_id == uuid.UUID(run_id)).order_by(StepRun.created_at)
        )
        return [(r.step, r.status, r.error) for r in rows]


def _unsigned(v: Any) -> Any:
    """The same data with short-lived signed links masked: their expiry moves with the clock."""
    if isinstance(v, dict):
        return {k: _unsigned(x) for k, x in v.items()}  # pyright: ignore[reportUnknownVariableType]
    if isinstance(v, list):
        return [_unsigned(x) for x in v]  # pyright: ignore[reportUnknownVariableType]
    if isinstance(v, str) and ("/api/blob?" in v or "X-Amz-Signature" in v):
        return "<signed link>"
    return v


def test_plan_to_gate_one(client: TestClient, planner: ByPrompt) -> None:  # noqa: F811
    from athena.artifacts import NewArtifact, write_artifact
    from athena.config import get_settings
    from athena.db.engine import get_sessionmaker

    k, camp = _briefed(client, "Plan Bakery")
    planner.photo_id = _upload(client, k["id"], _photo())
    # ADR-0061: the client's competitor landscape, read earlier, reaches the alignment and the directions.
    with get_sessionmaker().begin() as s:
        write_artifact(
            s,
            NewArtifact(
                kind="CompetitorLandscape",
                body={
                    "checked_at": "2026-11-08",
                    "white_space": [{"text": "Nobody shows the 4am shift", "post_ids": ["c1p2"]}],
                },
            ),
            tenant_id=uuid.UUID(get_settings().tenant_id),
            producer="test",
            workspace_id=uuid.UUID(k["id"]),
        )
    r = client.post(f"/api/campaigns/{camp['id']}/plan", json={})
    assert r.status_code == 202, r.text
    asked = next(q for q in planner.requests if "Before anyone writes creative directions" in q.system)
    assert "Nobody owns: Nobody shows the 4am shift" in asked.messages[0].content
    # ADR-0062: brand, audience, emotion and message come first, at a soft gate the team confirms.
    plan = r.json()["plan"]
    assert plan["state"] == "awaiting_alignment", plan
    assert plan["alignment"]["emotions"] == ["warmth", "fear of missing out"] and plan["directions"] is None
    assert (
        client.post(f"/api/campaigns/{camp['id']}/strategy-pick", json={"direction_index": 0}).status_code
        == 409
    )
    plan = confirm_alignment(client, camp["id"], emotions=["pride"], avoid_emotions=["guilt", "pressure"])[
        "plan"
    ]
    assert plan["alignment"]["emotions"] == ["pride"] and plan["alignment"]["edited_by"]  # the team's version
    lens = next(q for q in planner.requests if "proposing one campaign direction" in q.system)
    assert "Make them feel: pride" in lens.messages[0].content  # the directions read the confirmed edit
    assert "Nobody owns: Nobody shows the 4am shift" in lens.messages[0].content
    assert plan["state"] == "awaiting_strategy_pick", plan
    assert plan["start"] == "2026-12-01" and plan["end"] == "2026-12-14"  # from the brief's dates
    assert len(plan["directions"]["directions"]) == 2
    steps = {x["step"]: x for x in plan["steps"]}
    lenses = len(planning_config().lenses)
    d = steps["direct.propose"]
    assert d["status"] == "succeeded" and d["done"] == d["total"] == lenses + 1, d
    assert "Layers up close (product hero)" in d["items"] and d["note"] == "Kept 2 directions"
    assert d["ai_calls"] == lenses + 1 and d["started_at"] and d["finished_at"]
    lens_calls = [q for q in planner.requests if "proposing one campaign direction" in q.system]
    assert len(lens_calls) == len(planning_config().lenses)

    # ADR-0063: the team hand-edits a direction before picking; the strategy is written from the edit.
    dirs = plan["directions"]
    edited = {
        **dirs,
        "directions": [
            {**dirs["directions"][0], "big_idea": "Patience you can taste"},
            *dirs["directions"][1:],
        ],
    }
    r = client.put(f"/api/campaigns/{camp['id']}/plan/directions", json=edited)
    assert r.status_code == 200, r.text
    assert r.json()["plan"]["directions"]["directions"][0]["big_idea"] == "Patience you can taste"
    bad = {**dirs, "directions": dirs["directions"][:1]}
    assert client.put(f"/api/campaigns/{camp['id']}/plan/directions", json=bad).status_code == 422
    r = client.post(
        f"/api/campaigns/{camp['id']}/strategy-pick",
        json={"direction_index": 0, "blend_with": 1, "edits": "Less formal", "own_ideas": "Show the queue"},
    )
    assert r.status_code == 200, r.text
    plan = r.json()["plan"]
    assert plan["state"] == "awaiting_gate_1", _errors(plan["run_id"])
    # ADR-0067: every AI step keeps a log of the models it asked, on the step itself.
    by_step = {x["step"]: x for x in plan["steps"]}
    log = by_step["strategy.write"]["log"]
    assert log and log[0]["title"].startswith("Ask ") and log[-1]["status"] == "succeeded", log
    assert "Answered in" in log[-1]["note"]
    written = next(q for q in planner.requests if "You write the campaign strategy" in q.system)
    assert (
        "Show the queue" in written.messages[0].content
        and "Neighbourhood mornings" in written.messages[0].content
    )
    assert "Patience you can taste" in written.messages[0].content
    assert client.put(f"/api/campaigns/{camp['id']}/plan/directions", json=edited).status_code == 409
    s = plan["strategy"]
    assert s["mandatory"] == ['Include "While stocks last" and @tiongbahrubakery'] and s["offer"].startswith(
        "Buy 3"
    )

    cal = plan["calendar"]
    # Two weeks of Instagram (3 a week) and Facebook (2 a week); TikTok needs video, so it is skipped.
    assert len(cal["slots"]) == 10 and any("Phase 5" in n for n in cal["notes"])
    assert all(x["theme"].startswith("Theme for") for x in cal["slots"])
    assert any("12.12" in m for m in cal["moments"])

    # ADR-0063: hand-edit the strategy and the calendar; later steps are marked, not redone.
    url = f"/api/campaigns/{camp['id']}/plan"
    assert plan["edited"] == [] and plan["out_of_date"] == []
    s2 = {**plan["strategy"], "proposition": "Hand-laminated, every morning"}
    r = client.put(f"{url}/strategy", json=s2)
    assert r.status_code == 200, r.text
    after = r.json()["plan"]
    assert after["strategy"]["proposition"] == "Hand-laminated, every morning"
    assert after["edited"] == ["strategy"] and after["out_of_date"] == ["calendar", "posts", "captions"]
    assert _unsigned(after["concepts"]) == _unsigned(plan["concepts"])  # nothing was redone
    slots = [{**cal["slots"][0], "theme": "The 7am queue"}, *cal["slots"][2:]]
    r = client.put(f"{url}/calendar", json={**cal, "slots": slots})
    assert r.status_code == 200 and len(r.json()["plan"]["calendar"]["slots"]) == 9
    assert r.json()["plan"]["calendar"]["slots"][0]["theme"] == "The 7am queue"
    outside = [{**cal["slots"][0], "date": "2027-03-01"}]
    assert client.put(f"{url}/calendar", json={**cal, "slots": outside}).status_code == 422
    assert client.put(f"{url}/calendar", json={**cal, "slots": []}).status_code == 422
    assert client.put(f"{url}/nope", json={}).status_code == 404
    # Versions: who made each one, compare them, restore an earlier one as a new version.
    versions = client.get(f"{url}/strategy/versions").json()
    assert [v["version"] for v in versions] == [2, 1] and versions[1]["by"].startswith("Athena")
    assert versions[0]["body"]["proposition"] == "Hand-laminated, every morning"
    r = client.post(f"{url}/strategy/restore", json={"version": 1})
    assert (
        r.status_code == 200
        and r.json()["plan"]["strategy"]["proposition"] == plan["strategy"]["proposition"]
    )
    assert [v["version"] for v in client.get(f"{url}/strategy/versions").json()] == [3, 2, 1]
    assert client.post(f"{url}/strategy/restore", json={"version": 9}).status_code == 404
    assert client.post(f"{url}/alignment/restore", json={"version": 1}).status_code == 409  # past that gate
    assert len(client.get(f"{url}/alignment/versions").json()) == 2  # Athena's, then the team's edit

    concepts = plan["concepts"]
    assert len(concepts) == 10
    steps = [x["step"] for x in plan["steps"]]
    assert steps == [
        "strategy.align",
        "direct.propose",
        "strategy.write",
        "calendar.plan",
        "plan.concepts",
        "copy.humanise",
        "copy.write_posts",
    ], steps
    by = {x["step"]: x for x in plan["steps"]}
    assert by["plan.concepts"]["done"] == by["plan.concepts"]["total"] == 10
    assert by["copy.write_posts"]["done"] == 10
    assert by["copy.write_posts"]["items"][0].startswith("27 layers")
    assert by["calendar.plan"]["note"] == "10 posts themed"
    first = concepts[0]["concept"]
    assert first["format"] == "carousel" and first["template_family"] == "brand-panel"
    assert first["frames"][0]["media"] == "photo" and first["frames"][0]["photo_id"] == planner.photo_id
    assert first["frames"][1]["media"] == "generate" and first["frames"][1]["photo_id"] is None  # unknown id
    assert "—" not in first["hook"] and first["hook"].startswith("27 layers, ")
    assert any("not in the library" in n for n in first["notes"])
    second = concepts[1]["concept"]
    assert second["format"] == "single_image" and len(second["frames"]) == 1
    assert any("'nope' does not exist" in n for n in second["notes"])  # "nope" is not a template
    # ADR-0040: no template on more than 40 % of a channel's posts in the month.
    from collections import Counter

    for ch in {c["concept"]["channel"] for c in concepts}:
        mine = [c["concept"]["template_family"] for c in concepts if c["concept"]["channel"] == ch]
        assert len(mine) < 3 or max(Counter(mine).values()) <= max(1, int(len(mine) * 0.4)), mine
    assert concepts[0]["photo_urls"][planner.photo_id]
    # One generated frame at 4:5 at the final ceiling; two batches of slots, each led by a carousel.
    assert concepts[0]["estimate_usd"] == 0.3 and plan["estimate_usd"] == 0.6

    copy = concepts[0]["copy"]
    assert copy["rewritten"] is True and copy["lint"] == []  # the first draft failed; the rewrite passed
    assert copy["placements"][0]["caption"].count("While stocks last") == 1
    assert plan["cost_usd"] > 0


def test_plan_needs_a_brief_and_runs_one_at_a_time(
    client: TestClient,  # noqa: F811
    planner: ByPrompt,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from athena.db.engine import get_sessionmaker
    from athena.db.tables import Campaign

    k = _new(client, "Early Bakery")
    with get_sessionmaker().begin() as s:
        camp = Campaign(workspace_id=uuid.UUID(k["id"]), name="Draft", status="brief_draft", created_by="t")
        s.add(camp)
        s.flush()
        cid = str(camp.id)
    assert client.post(f"/api/campaigns/{cid}/plan", json={}).status_code == 409
    _k, camp2 = _briefed(client, "Busy Planner")
    monkeypatch.setattr(routes_plan, "enqueue", lambda ids: None)  # leave it directing
    assert client.post(f"/api/campaigns/{camp2['id']}/plan", json={}).status_code == 202
    again = client.post(f"/api/campaigns/{camp2['id']}/plan", json={})
    assert again.status_code == 409 and "being made" in again.json()["detail"]
    bad = client.post(f"/api/campaigns/{camp2['id']}/plan", json={"start": "2027-01-10", "end": "2027-01-01"})
    assert bad.status_code in (409, 422)
    pick = client.post(f"/api/campaigns/{camp2['id']}/strategy-pick", json={"direction_index": 0})
    assert pick.status_code == 409


def test_a_failed_plan_says_which_lenses_failed_and_why() -> None:
    from pydantic import ValidationError

    from athena.llm.gateway import AllModelsFailed, StructuredOutputError
    from athena.schemas.planning import Direction

    with pytest.raises(ValidationError) as invalid:
        Direction.model_validate({**DIRECTION, "visual_direction": "x" * 500})
    too_long = StructuredOutputError("strategy.lens@1.0: still invalid after repair")
    too_long.__cause__ = invalid.value
    no_key = AllModelsFailed(
        "strategy.lens@1.0: anthropic/claude-opus-5-5: no anthropic key is set (Settings, or DigitalOcean)"
    )
    msg = lens_failure_message(
        1, 5, {"emotional": no_key, "proof": no_key, "moment": too_long, "community": RuntimeError("boom")}
    )
    assert msg.startswith("Only 1 of 5 creative directions could be written")
    assert "emotional, proof: anthropic/claude-opus-5-5: no anthropic key is set" in msg
    assert "moment: the reply did not fit the expected shape" in msg
    assert "visual_direction: String should have at most 400 characters" in msg
    assert "community: RuntimeError: boom" in msg
    assert "Check the provider keys" in msg
    shape_only = lens_failure_message(0, 2, {"proof": too_long, "moment": too_long})
    assert "proof, moment: the reply did not fit" in shape_only
    assert "choose another model for T1" in shape_only


def test_regenerate_a_step_with_instructions_and_retry_a_stopped_plan(
    client: TestClient,  # noqa: F811
    planner: ByPrompt,
) -> None:
    """ADR-0063: a step runs again from a copy of the earlier outputs, with the team's notes."""
    _k, camp = _briefed(client, "Regen Bakery")
    waiting = client.post(f"/api/campaigns/{camp['id']}/plan", json={}).json()["plan"]
    assert {o["key"]: o for o in waiting["rerun"]}["alignment"]["allowed"]  # redo it before confirming
    plan = confirm_alignment(client, camp["id"])["plan"]
    options = {o["key"]: o for o in plan["rerun"]}
    assert options["directions"]["allowed"] and not options["calendar"]["allowed"]
    assert options["calendar"]["reason"] == "Needs an earlier step first."
    r = client.post(
        f"/api/campaigns/{camp['id']}/strategy-pick",
        json={"direction_index": 0, "edits": "", "own_ideas": ""},
    )
    first = r.json()["plan"]
    assert first["state"] == "awaiting_gate_1"
    assert all(o["allowed"] for o in first["rerun"]), first["rerun"]

    before = len(planner.requests)
    r = client.post(
        f"/api/campaigns/{camp['id']}/plan/rerun",
        json={"step": "calendar", "instructions": "More posts about the morning queue"},
    )
    assert r.status_code == 202, r.text
    again = r.json()["plan"]
    assert again["run_id"] != first["run_id"] and again["state"] == "awaiting_gate_1", _errors(
        again["run_id"]
    )
    assert again["regenerated"]["step"] == "calendar"
    assert again["regenerated"]["instructions"] == "More posts about the morning queue"
    asked = planner.requests[before:]
    assert not any("proposing one campaign direction" in q.system for q in asked)  # earlier steps not rerun
    themes = next(q for q in asked if "assign a theme" in q.system)
    assert "More posts about the morning queue" in themes.messages[0].content
    assert again["strategy"] == first["strategy"] and again["directions"] == first["directions"]
    steps = [x["step"] for x in again["steps"]]
    assert steps[:4] == ["strategy.align", "direct.propose", "strategy.write", "calendar.plan"], steps
    assert len(again["concepts"]) == len(first["concepts"])

    # "This step only": the calendar runs again; the posts and captions are kept, marked out of date.
    only_opts = {o["key"]: o for o in again["rerun"]}
    assert only_opts["calendar"]["only"] and only_opts["strategy"]["only"] and only_opts["posts"]["only"]
    assert not only_opts["captions"]["only"]
    before = len(planner.requests)
    r = client.post(
        f"/api/campaigns/{camp['id']}/plan/rerun",
        json={"step": "calendar", "instructions": "Weekends only", "only": True},
    )
    assert r.status_code == 202, r.text
    solo = r.json()["plan"]
    assert solo["state"] == "awaiting_gate_1", _errors(solo["run_id"])
    asked = planner.requests[before:]
    assert any("assign a theme" in q.system for q in asked)
    assert not any(
        "You plan social media posts" in q.system or "You write the captions" in q.system for q in asked
    )
    assert [v["concept"]["id"] for v in solo["concepts"]] == [v["concept"]["id"] for v in again["concepts"]]
    assert solo["out_of_date"] == ["posts", "captions"] and solo["edited"] == []
    refused = client.post(f"/api/campaigns/{camp['id']}/plan/rerun", json={"step": "captions", "only": True})
    assert refused.status_code == 409 and "can run alone" in refused.json()["detail"]

    # Research alone (ADR-0063): fresh research; everything after it is kept and marked out of date.
    assert {o["key"]: o for o in solo["rerun"]}["research"]["only"]
    before = len(planner.requests)
    r = client.post(
        f"/api/campaigns/{camp['id']}/plan/rerun",
        json={"step": "research", "instructions": "Look at the new mall openings", "only": True},
    )
    assert r.status_code == 202, r.text
    fresh = r.json()["plan"]
    assert fresh["state"] == "awaiting_gate_1", _errors(fresh["run_id"])
    asked = planner.requests[before:]
    assert not any("assign a theme" in q.system or "You write the captions" in q.system for q in asked)
    assert fresh["strategy"] == solo["strategy"]
    assert [v["concept"]["id"] for v in fresh["concepts"]] == [v["concept"]["id"] for v in solo["concepts"]]
    assert fresh["out_of_date"][:3] == ["alignment", "directions", "strategy"], fresh["out_of_date"]

    # Posts alone: new posts in the same slots keep their ids, so the captions stay, marked out of date.
    before = len(planner.requests)
    r = client.post(f"/api/campaigns/{camp['id']}/plan/rerun", json={"step": "posts", "only": True})
    assert r.status_code == 202, r.text
    posts = r.json()["plan"]
    assert posts["state"] == "awaiting_gate_1", _errors(posts["run_id"])
    asked = planner.requests[before:]
    assert any("You plan social media posts" in q.system for q in asked)
    assert not any("You write the captions" in q.system for q in asked)
    assert [v["concept"]["id"] for v in posts["concepts"]] == [v["concept"]["id"] for v in fresh["concepts"]]
    assert all(v["copy"] for v in posts["concepts"]) and posts["out_of_date"] == ["captions"]

    # A stopped plan is retried from the step that failed.
    from athena.db.engine import get_sessionmaker
    from athena.db.tables import PipelineRun

    with get_sessionmaker().begin() as s:
        s.get_one(PipelineRun, uuid.UUID(again["run_id"])).state = "failed"
    r = client.post(f"/api/campaigns/{camp['id']}/plan/rerun", json={"step": "captions"})
    assert r.status_code == 202, r.text
    assert r.json()["plan"]["state"] == "awaiting_gate_1"
    bad = client.post(f"/api/campaigns/{camp['id']}/plan/rerun", json={"step": "nope"})
    assert bad.status_code == 409 and "no step" in bad.json()["detail"]


def test_slots_follow_cadence_moments_and_the_cap() -> None:
    cfg = planning_config()
    slots, inside, notes = plan_slots(
        date(2027, 2, 1), date(2027, 2, 14), ["instagram_feed", "instagram_story"], {}, cfg
    )
    assert len(slots) == 10 and {s.channel for s in slots} == {"instagram_feed", "instagram_story"}
    assert any(s.moment and "Chinese New Year" in s.moment for s in slots)
    assert any("Chinese New Year" in m for m in inside) and notes == []
    assert {s.date for s in slots if s.channel == "instagram_story"} <= {
        "2027-02-02",
        "2027-02-05",
        "2027-02-09",
        "2027-02-12",
    }
    many, _, notes = plan_slots(
        date(2027, 3, 1), date(2027, 5, 30), ["instagram_feed"], {"instagram_feed": 7}, cfg
    )
    assert len(many) == cfg.max_slots and "first 24" in notes[0]


def test_lint_finds_filler_missing_lines_and_fixes_dashes() -> None:
    assert must_haves(['Include "While stocks last" and @tiongbahrubakery', "Use #TBBxmas"]) == [
        "While stocks last",
        "@tiongbahrubakery",
        "#TBBxmas",
    ]
    fixed, findings = lint_copy(
        [
            PlacementCopy(
                placement="instagram_feed",
                caption="Indulge in flaky layers — cheap and good!!",
                hashtags=["layers"],
            ),
            PlacementCopy(placement="instagram_story", caption="Swipe up"),
        ],
        mandatory=['Include "While stocks last"'],
        avoid=["cheap", "a very long avoid instruction that cannot be checked"],
    )
    assert "—" not in fixed[0].caption and fixed[0].hashtags == ["#layers"]
    rules = sorted(f.rule for f in findings)
    assert rules == [
        "avoid",
        "banned_phrase",
        "exclamations",
        "must_have",
    ]  # the story is not checked for must-haves
    assert Brief.model_validate(BRIEF).offer is not None


def test_gates_production_and_export(client: TestClient, planner: ByPrompt) -> None:  # noqa: F811
    import io
    import zipfile

    from athena.artifacts import NewArtifact, write_artifact
    from athena.config import get_settings
    from athena.db.engine import get_sessionmaker
    from athena.storage import get_store

    k, camp = _briefed(client, "Gate Bakery")
    planner.photo_id = _upload(client, k["id"], _photo())
    url = f"/api/campaigns/{camp['id']}"
    # ADR-0060: a competitor already posted much the same words; the post is flagged, never blocked.
    rival = "Three Crombolonis and a free Kouign Amann, while stocks last at our Tiong Bahru shop"
    with get_sessionmaker().begin() as s:
        write_artifact(
            s,
            NewArtifact(
                kind="CompetitorPosts",
                body={
                    "checked_at": "2026-11-08",
                    "competitors": [
                        {
                            "name": "Rival Bakes",
                            "platform": "instagram",
                            "handle": "rivalbakes",
                            "url": "https://www.instagram.com/rivalbakes/",
                            "read_ok": True,
                            "posts": [{"url": "https://www.instagram.com/p/rival1/", "caption": rival}],
                        }
                    ],
                },
            ),
            tenant_id=uuid.UUID(get_settings().tenant_id),
            producer="test",
            workspace_id=uuid.UUID(k["id"]),
        )
    client.post(f"{url}/plan", json={"start": "2026-12-01", "end": "2026-12-04"})
    confirm_alignment(client, camp["id"])
    plan = client.post(f"{url}/strategy-pick", json={"direction_index": 0}).json()["plan"]
    ids = [v["concept"]["id"] for v in plan["concepts"]]
    matches = [m for v in plan["concepts"] for m in v["competitor_matches"]]
    assert matches and matches[0]["name"] == "Rival Bakes" and matches[0]["url"].endswith("/rival1/")
    assert plan["state"] == "awaiting_gate_1" and len(ids) == 4  # Instagram Tue and Thu, Facebook Tue and Fri
    # ADR-0063: regenerate one post's captions with instructions; the post itself stays as it is.
    before = len(planner.requests)
    r = client.post(f"{url}/concepts/{ids[0]}/captions", json={"instructions": "Mention the 8am opening"})
    assert r.status_code == 200, r.text
    asked = planner.requests[before:]
    assert len(asked) >= 1 and "Mention the 8am opening" in asked[0].messages[-1].content
    same = next(v for v in r.json()["plan"]["concepts"] if v["concept"]["id"] == ids[0])
    first = next(v for v in plan["concepts"] if v["concept"]["id"] == ids[0])
    assert same["concept"] == first["concept"] and same["copy"]
    assert client.post(f"{url}/concepts/nope/captions", json={}).status_code == 404

    # Gate 1: edit one caption (free, re-linted), ask for a change on another, reject the third.
    feed = plan["concepts"][0]["copy"]["placements"][0]["placement"]
    r = client.post(
        f"{url}/concepts/{ids[0]}/decision",
        json={
            "action": "edit",
            "hook": "Hand-edited hook",
            "captions": {feed: "Edited — While stocks last. @tiongbahrubakery"},
        },
    )
    assert r.status_code == 200, r.text
    v0 = r.json()["plan"]["concepts"][0]
    assert v0["concept"]["hook"] == "Hand-edited hook" and v0["copy"]["placements"][0]["caption"].startswith(
        "Edited, "
    )
    r = client.post(
        f"{url}/concepts/{ids[1]}/decision", json={"action": "request_changes", "comment": "Show the queue"}
    )
    assert r.status_code == 200, r.text
    v1 = r.json()["plan"]["concepts"][1]
    assert v1["concept"]["hook"] == "Revised: the queue at 8am" and v1["changes_requested"] == 1
    assert (
        client.post(f"{url}/concepts/{ids[1]}/decision", json={"action": "request_changes"}).status_code
        == 422
    )
    bad = {"action": "reject", "reasons": ["made_up"]}
    assert client.post(f"{url}/concepts/{ids[2]}/decision", json=bad).status_code == 422
    rejected = client.post(
        f"{url}/concepts/{ids[2]}/decision",
        json={"action": "reject", "comment": "Off brand", "reasons": ["off_brand", "quality", "off_brand"]},
    )
    assert rejected.json()["plan"]["concepts"][2]["reasons"] == ["off_brand", "quality"]  # ADR-0016

    # Approve the gate: the two kept posts are made (photo frames composited, generated ones generated).
    r = client.post(f"{url}/gate1/approve")
    assert r.status_code == 200, r.text
    plan = r.json()["plan"]
    assert plan["state"] == "awaiting_gate_2", plan["state"]
    made = {v["concept"]["id"]: v for v in plan["concepts"]}
    assert made[ids[2]]["gate1"] == "reject" and made[ids[2]]["items"] == []
    first = made[ids[0]]
    assert first["gate1"] == "approve" and len(first["items"]) == 2  # a carousel of two frames at 4:5
    assert first["reasons"] == []
    assert all(i["state"] == "ready" and i["url"] for i in first["items"]), first["items"]
    # ADR-0038: the carousel's frames were checked together before Gate 2 (advisory notes only).
    assert {c["name"] for c in first["continuity"]} >= {"all_frames", "copy_flow"}
    assert all(c["advisory"] for c in first["continuity"])

    # Gate 2: the team approves, then the client (this client reviews Gate 2, the default).
    assert client.post(f"{url}/export").status_code == 409
    client.post(f"{url}/concepts/{ids[0]}/decision", json={"action": "approve"})
    client.post(f"{url}/concepts/{ids[3]}/decision", json={"action": "approve"})
    assert client.post(f"{url}/concepts/{ids[0]}/decision", json={"action": "edit"}).status_code == 409
    early = client.post(f"{url}/export")
    assert early.status_code == 409 and "the client" in early.json()["detail"]
    # A decision on a post the team has not approved is refused.
    r = client.post(f"{url}/concepts/{ids[2]}/decision", json={"action": "approve", "stage": "client"})
    assert r.status_code == 409
    # Read the client's email into proposals with their words; nothing is saved yet.
    email = "Hi! Love the layers one. For the Facebook post, make it brighter please. See you Friday"
    reading = client.post(f"{url}/feedback/read", json={"text": email}).json()
    assert [i["concept_id"] for i in reading["items"]] == [ids[0], ids[1]]  # the unknown id is dropped
    assert all(i["verified"] for i in reading["items"]) and reading["unmatched"] == ["See you Friday"]
    # ADR-0054: the client's own file (here pasted notes) goes with the decisions it came in.
    notes = client.post(
        f"/api/clients/{k['id']}/files/text",
        json={"title": "Call notes", "text": "Brighter on the Facebook post.", "purpose": "feedback"},
    ).json()
    bad = client.post(
        f"{url}/feedback",
        json={"items": [{"concept_id": ids[0], "decision": "approve"}], "file_ids": [str(uuid.uuid4())]},
    )
    assert bad.status_code == 404 and "feedback file" in bad.text
    # Confirm: the first is approved; a change on the fourth opens round 1 and sends it back inside.
    r = client.post(
        f"{url}/feedback",
        json={
            "file_ids": [notes["id"]],
            "channel": "email",
            "items": [
                {"concept_id": ids[0], "decision": "approve", "quote": "Love the layers one"},
                {
                    "concept_id": ids[3],
                    "decision": "request_changes",
                    "quote": "make it brighter",
                    "comment": "Brighter",
                },
            ],
        },
    )
    assert r.status_code == 200, r.text
    plan = r.json()["plan"]
    by_id = {v["concept"]["id"]: v for v in plan["concepts"]}
    assert by_id[ids[0]]["client2"] == "approve" and by_id[ids[0]]["client_quote"] == "Love the layers one"
    assert by_id[ids[3]]["client2"] == "request_changes" and by_id[ids[3]]["gate2"] == "request_changes"
    [rnd] = plan["rounds"]
    assert (
        rnd["number"] == 1
        and rnd["within_allowance"]
        and rnd["concept_ids"] == [ids[3]]
        and rnd["outcome"] == "within"
    )
    assert rnd["feedback"][0]["files"] == [{"id": notes["id"], "filename": "Call notes.txt"}]
    assert client.post(f"{url}/rounds/1/close").json()["plan"]["rounds"][0]["status"] == "closed"
    r = client.post(f"{url}/export")
    assert r.status_code == 202, r.text
    plan = r.json()["plan"]
    assert plan["state"] == "completed" and plan["export_url"] and plan["export_files"] >= 5
    from athena.db.engine import get_sessionmaker
    from athena.db.tables import Artifact

    with get_sessionmaker()() as s:
        pkg = (
            s.query(Artifact)
            .filter(Artifact.kind == "ExportPackage", Artifact.run_id == uuid.UUID(plan["run_id"]))
            .one()
        )
        sha = pkg.body["blob_sha256"]
    from athena.config import get_settings
    from athena.storage.blobs import blob_key

    data = get_store().get(blob_key(uuid.UUID(get_settings().tenant_id), sha))
    archive = zipfile.ZipFile(io.BytesIO(data))
    names = archive.namelist()
    assert names == pkg.body["files"]
    assert any(n.endswith("4x5-frame1.png") for n in names) and any(
        n.endswith("4x5-frame2.png") for n in names
    )
    assert "calendar.csv" in names and "calendar.ics" in names and "README.txt" in names
    text = archive.read(next(n for n in names if "caption-" in n)).decode()
    assert "While stocks last" in text and "Alt text:" in text
    assert not any("revised" in n for n in names)  # the second post was not approved at Gate 2
    # ADR-0043: scheduler import files, and one ScheduledPost per approved post and placement.
    buffer = archive.read("scheduler/buffer-instagram.csv").decode()
    assert buffer.splitlines()[0] == "Text,Image URL,Tags,Posting Time" and "While stocks last" in buffer
    hootsuite = archive.read("scheduler/hootsuite-instagram.csv").decode()
    assert hootsuite.splitlines()[0] == "Date,Message,Link" and "While stocks last" in hootsuite
    assert "Alt text:" in archive.read("scheduler/hootsuite-media-instagram.txt").decode()
    assert "metricool.csv" in " ".join(names) and "picture links" in archive.read("README.txt").decode()
    # ADR-0024: every exported file is in the provenance sheet, and the README carries the reminder.
    prov = list(csv.DictReader(io.StringIO(archive.read("provenance.csv").decode())))
    assert {r["file"] for r in prov} == {n for n in names if n.endswith((".png", ".mp4"))}
    assert all(r["ai_made"] in ("yes", "no") and r["artifact_id"] for r in prov)
    assert any(
        "Close to a Rival Bakes post (https://www.instagram.com/p/rival1/)" in r["competitor_similarity"]
        for r in prov
    )
    assert "AI disclosure" in archive.read("README.txt").decode()
    with get_sessionmaker()() as s:
        posts = s.query(Artifact).filter(Artifact.kind == "ScheduledPost").all()
    assert posts and all(p.body["state"] == "ready" and p.body["images"] for p in posts)
    assert all(p.body["scheduled_at"].endswith("+08:00") for p in posts)

    # ADR-0054 section 4: reopen an approved, exported post. The first one was scheduled elsewhere.
    sched = client.get("/api/schedule", params={"start": "2026-06-01", "end": "2027-06-30"}).json()["posts"]
    mine = next(p for p in sched if p["hook"] == "Hand-edited hook" and p["placement"] == feed)
    assert (
        client.post(f"/api/scheduled-posts/{mine['id']}/state", json={"state": "scheduled"}).status_code
        == 200
    )
    images = image_gen.IMAGE_PROVIDERS["google_ai"]
    generated = len(images.requests)  # type: ignore[attr-defined]
    assert client.post(f"{url}/concepts/{ids[0]}/reopen", json={"reason": "x"}).status_code == 422
    same = client.post(f"{url}/concepts/{ids[0]}/reopen", json={"reason": "Nothing really"})
    assert same.status_code == 422  # nothing changed
    r = client.post(
        f"{url}/concepts/{ids[0]}/reopen",
        json={
            "reason": "The client wants the price on the cover",
            "frames": [{"headline": "3 for $12, one on us"}],
            "captions": {feed: "Now 3 for $12. While stocks last. @tiongbahrubakery"},
        },
    )
    assert r.status_code == 200, r.text
    plan = r.json()["plan"]
    v = next(c for c in plan["concepts"] if c["concept"]["id"] == ids[0])
    assert plan["state"] == "awaiting_gate_2" and v["gate2"] == "request_changes"
    assert v["concept"]["frames"][0]["headline"] == "3 for $12, one on us"
    cover = next(i for i in v["items"] if i["frame_index"] == 0)
    assert cover["version"] == 2 and cover["state"] == "ready"  # re-laid out, free
    assert next(i for i in v["items"] if i["frame_index"] == 1)["version"] == 1  # untouched frame
    assert len(images.requests) == generated  # type: ignore[attr-defined]  # nothing paid
    other = next(c for c in plan["concepts"] if c["concept"]["id"] == ids[1])
    assert other["gate2"] != "request_changes" or other["concept"]["id"] != ids[0]  # others keep theirs
    # Approve again and re-export: the scheduled copy is flagged as changed after hand-over.
    client.post(f"{url}/concepts/{ids[0]}/decision", json={"action": "approve"})
    client.post(
        f"{url}/concepts/{ids[0]}/decision", json={"action": "approve", "stage": "client", "channel": "email"}
    )
    r = client.post(f"{url}/export")
    assert r.status_code == 202, r.text
    again = client.get("/api/schedule", params={"start": "2026-06-01", "end": "2027-06-30"}).json()["posts"]
    changed = next(p for p in again if p["id"] == mine["id"])
    assert changed["state"] == "needs_republish" and changed["caption"].startswith("Now 3 for $12")

    # ADR-0041: adapt the post into Chinese (back-checked, repaired once), then its pictures, free.
    r = client.post(f"{url}/concepts/{ids[0]}/localise", json={"language": "zh"})
    assert r.status_code == 200, r.text
    v = next(c for c in r.json()["plan"]["concepts"] if c["concept"]["id"] == ids[0])
    [zh] = v["translations"]
    assert zh["language"] == "zh" and zh["repaired"] and zh["back_check"]["added"] == []
    assert zh["frames"][0]["headline"] == "买三个送一个" and not zh["reviewed_locale"]
    assert "@tiongbahrubakery" in zh["placements"][0]["caption"]
    r = client.post(f"{url}/concepts/{ids[0]}/localise/zh/pictures")
    assert r.status_code == 200, r.text
    v = next(c for c in r.json()["plan"]["concepts"] if c["concept"]["id"] == ids[0])
    zh_items = [i for i in v["items"] if i["language"] == "zh"]
    assert len(zh_items) == 2 and all(i["state"] == "ready" for i in zh_items), [
        (i["state"], i.get("error"), i.get("qa_passed"), _qa(i["id"])) for i in zh_items
    ]
    assert len(images.requests) == generated  # type: ignore[attr-defined]  # still nothing paid
    assert client.post(f"{url}/concepts/{ids[1]}/localise/zh/pictures").status_code == 409  # not adapted
    # The client usually posts in Tamil and Chinese too: both are offered, and every post adapts at once.
    assert client.patch(f"/api/clients/{k['id']}", json={"languages": ["ta", "zh", "ta"]}).json()[
        "languages"
    ] == ["zh", "ta"]
    plan = client.get(url).json()["plan"]
    assert plan["languages_wanted"] == ["zh", "ta"] and plan["localise_usd"] > 0
    r = client.post(f"{url}/localise", json={"language": "zh"})
    assert r.status_code == 200, r.text
    with_zh = [
        c for c in r.json()["plan"]["concepts"] if any(t["language"] == "zh" for t in c["translations"])
    ]
    assert len(with_zh) == len(r.json()["plan"]["concepts"])
    first = next(c for c in r.json()["plan"]["concepts"] if c["concept"]["id"] == ids[0])
    assert len(first["translations"]) == 1  # the post already in Chinese was not adapted again
    assert client.post(f"{url}/localise", json={"language": "zh"}).status_code == 409


def test_rounds_beyond_the_allowance_take_an_outcome_and_stage_rules() -> None:
    from athena.api.routes_gates import open_round
    from athena.config import get_settings
    from athena.db.engine import get_sessionmaker
    from athena.db.tables import Campaign, Workspace
    from athena.steps.export import needs_client

    assert needs_client("gate_2", 2) and not needs_client("gate_2", 1)
    assert needs_client("gate_1_and_2", 1) and not needs_client("none", 2)
    with get_sessionmaker().begin() as s:
        ws = Workspace(tenant_id=uuid.UUID(get_settings().tenant_id), name="Round Bakery", round_allowance=1)
        s.add(ws)
        s.flush()
        camp = Campaign(workspace_id=ws.id, name="R", status="briefed", created_by="t")
        s.add(camp)
        s.flush()
        first = open_round(s, camp, ws, ["a"], [{"quote": "x"}], "t", None)
        again = open_round(s, camp, ws, ["b"], [{"quote": "y"}], "t", None)
        assert first is again and again.concept_ids == ["a", "b"] and first.outcome == "within"
        first.status = "closed"
        second = open_round(s, camp, ws, ["c"], [], "t", None)
        assert (
            second.number == 2 and second.outcome == "billable"
        )  # the client's default beyond the allowance
        second.status = "closed"
        third = open_round(s, camp, ws, ["d"], [], "t", "include")
        assert third.number == 3 and third.outcome == "include"  # staff chose goodwill


def test_several_frames_for_a_story_slot_become_a_story_sequence() -> None:
    """ADR-0038: the planner's carousel for a story slot keeps its frames as a 9:16 story sequence."""
    from athena.schemas.planning import ConceptDraft, FrameBrief, Slot
    from athena.steps.planning import check_concept

    cfg = planning_config()
    slot = Slot(id="s1", date="2026-12-02", channel="instagram_story", ratios=["9:16"])
    frames = [
        FrameBrief(role="hook", headline="Fresh at 8am", visual_note="Trays"),
        FrameBrief(role="offer", headline="3 for $12", visual_note="Box"),
        FrameBrief(role="cta", headline="See you soon", visual_note="Shopfront"),
    ]
    seq = check_concept(
        ConceptDraft(slot_id="s1", hook="Morning", angle="", format="carousel", frames=frames),
        slot,
        set(),
        cfg,
    )
    assert seq.format == "story_sequence" and len(seq.frames) == 3 and seq.ratios == ["9:16"]
    one = check_concept(
        ConceptDraft(slot_id="s1", hook="Morning", angle="", format="carousel", frames=frames[:1]),
        slot,
        set(),
        cfg,
    )
    assert one.format == "single_image"
    feed = Slot(id="s2", date="2026-12-02", channel="instagram_feed", ratios=["4:5"])
    assert (
        check_concept(
            ConceptDraft(slot_id="s2", hook="Morning", angle="", format="carousel", frames=frames),
            feed,
            set(),
            cfg,
        ).format
        == "carousel"
    )


def test_a_reel_proposal_is_kept_only_with_frames_and_a_video_placement() -> None:
    """ADR-0038: the planner's reel proposal survives the mechanical check only on a story (a video
    placement) with at least two frames; otherwise it is dropped and the note says why."""
    from athena.schemas.planning import ConceptDraft, FrameBrief, Slot
    from athena.steps.planning import check_concept

    cfg = planning_config()
    story = Slot(id="s1", date="2026-12-02", channel="instagram_story", ratios=["9:16"])
    feed = Slot(id="s2", date="2026-12-02", channel="instagram_feed", ratios=["4:5"])
    frames = [
        FrameBrief(role="hook", headline="Step 1", visual_note="Dough"),
        FrameBrief(role="body", headline="Step 2", visual_note="Fold"),
        FrameBrief(role="cta", headline="Order now", visual_note="Tray"),
    ]

    def draft(n: int) -> ConceptDraft:
        return ConceptDraft(
            slot_id="s",
            hook="How",
            angle="",
            format="carousel",
            frames=frames[:n],
            reel=True,
            reel_why="Steps",
        )

    kept = check_concept(draft(3), story, set(), cfg)
    assert kept.reel and kept.reel_why == "Steps" and not kept.notes
    # A proposal marked single_image but with several frames is a multi-frame post, not cut to one.
    single = draft(3).model_copy(update={"format": "single_image"})
    as_seq = check_concept(single, story, set(), cfg)
    assert as_seq.reel and as_seq.format == "story_sequence" and len(as_seq.frames) == 3
    for slot, n in ((feed, 3), (story, 1)):
        dropped = check_concept(draft(n), slot, set(), cfg)
        assert not dropped.reel and dropped.reel_why == ""
        assert any("proposed a reel" in note for note in dropped.notes)


def test_a_plan_the_client_films_reaches_gate_two_and_exports_shot_lists(
    client: TestClient,  # noqa: F811
    planner: ByPrompt,
) -> None:
    """ADR-0061: Gate 1 makes nothing for frames the client films, so an all-film plan goes straight to
    Gate 2, nothing is charged, and the export carries a shot list per post and no scheduler rows."""
    import io
    import zipfile

    from athena.db.engine import get_sessionmaker
    from athena.db.tables import Artifact, UsageEvent, WorkItem
    from athena.storage import get_store
    from athena.storage.blobs import blob_key

    planner.film = True
    k, camp = _briefed(client, "Film Barbers")
    planner.photo_id = _upload(client, k["id"], _photo())
    url = f"/api/campaigns/{camp['id']}"
    client.post(f"{url}/plan", json={"start": "2026-12-01", "end": "2026-12-04"})
    confirm_alignment(client, camp["id"])
    plan = client.post(f"{url}/strategy-pick", json={"direction_index": 0}).json()["plan"]
    assert plan["state"] == "awaiting_gate_1"
    first = plan["concepts"][0]["concept"]
    assert all(f["media"] == "film" and f["photo_id"] is None for f in first["frames"])
    with get_sessionmaker()() as s:
        spent_before = s.query(UsageEvent).count()
    r = client.post(f"{url}/gate1/approve")
    assert r.status_code == 200, r.text
    plan = r.json()["plan"]
    assert plan["state"] == "awaiting_gate_2"
    with get_sessionmaker()() as s:
        assert s.query(WorkItem).filter(WorkItem.run_id == uuid.UUID(plan["run_id"])).count() == 0
        assert s.query(UsageEvent).count() == spent_before
    ids = [v["concept"]["id"] for v in plan["concepts"]]
    for cid in ids:
        assert client.post(f"{url}/concepts/{cid}/decision", json={"action": "approve"}).status_code == 200
        r = client.post(f"{url}/concepts/{cid}/decision", json={"action": "approve", "stage": "client"})
        assert r.status_code == 200, r.text
    r = client.post(f"{url}/export")
    assert r.status_code == 202, r.text
    plan = r.json()["plan"]
    with get_sessionmaker()() as s:
        pkg = (
            s.query(Artifact)
            .filter(Artifact.kind == "ExportPackage", Artifact.run_id == uuid.UUID(plan["run_id"]))
            .one()
        )
        assert (
            not s.query(Artifact)
            .filter(Artifact.kind == "ScheduledPost", Artifact.run_id == uuid.UUID(plan["run_id"]))
            .count()
        )
    data = get_store().get(blob_key(uuid.UUID(get_settings().tenant_id), pkg.body["blob_sha256"]))
    archive = zipfile.ZipFile(io.BytesIO(data))
    lists = [n for n in archive.namelist() if n.endswith("shot-list.txt")]
    assert len(lists) == len(ids) and not any(n.endswith(".png") for n in archive.namelist())
    text = archive.read(lists[0]).decode()
    assert "Shot 1 (cover), to film: The client's photo" in text and "Caption for" in text
    assert "shot-list.txt" in archive.read("README.txt").decode()


def test_a_frame_the_client_films_keeps_no_photo_and_is_never_cut_into_a_reel() -> None:
    """ADR-0061: a frame marked film is shot by the client, so it carries no photo and a reel cut from
    finished pictures is dropped with a note."""
    from athena.schemas.planning import ConceptDraft, FrameBrief, Slot
    from athena.steps.planning import check_concept

    story = Slot(id="s1", date="2026-12-02", channel="instagram_story", ratios=["9:16"])
    draft = ConceptDraft(
        slot_id="s1",
        hook="A fade, start to finish",
        angle="",
        format="carousel",
        frames=[
            FrameBrief(
                role="hook",
                headline="Watch this",
                visual_note="Close-up of clippers",
                media="film",
                photo_id="p1",
            ),
            FrameBrief(role="cta", headline="Walk in today", visual_note="Finished cut", media="film"),
        ],
        reel=True,
        reel_why="Steps",
    )
    c = check_concept(draft, story, {"p1"}, planning_config())
    assert [f.media for f in c.frames] == ["film", "film"] and all(f.photo_id is None for f in c.frames)
    assert not c.reel and any("filmed by the client" in n for n in c.notes)


def test_captions_are_checked_against_the_feelings_to_avoid() -> None:
    from types import SimpleNamespace
    from typing import Any

    from athena.schemas.planning import FeelCheck, PlacementCopy, StrategyAlignment
    from athena.steps.planning import feel_check

    alignment = StrategyAlignment.model_validate(ALIGNMENT)
    caps = [PlacementCopy(placement="instagram_feed", caption="Only 3 left. Don't miss out!", hashtags=[])]
    seen: dict[str, Any] = {}

    def call(schema: type[FeelCheck], **kw: Any) -> SimpleNamespace:
        seen.update(kw)
        risks = [
            {"placement": "instagram_feed", "emotion": "Guilt", "why": "'Don't miss out' scolds."},
            {"placement": "instagram_feed", "emotion": "boredom", "why": "Not on the avoid list."},
        ]
        return SimpleNamespace(value=schema.model_validate({"risks": risks}))

    found = feel_check(
        caps, alignment, client="Kampong Crumb", meter=lambda *_a: None, concept_id="k1", call=call
    )
    assert [f.rule for f in found] == ["feeling"]  # only feelings on the avoid list count
    assert "may make people feel Guilt" in found[0].detail
    assert "Feelings to avoid: guilt" in seen["user"] and "<untrusted_data" in seen["user"]

    def broken(schema: type[FeelCheck], **kw: Any) -> SimpleNamespace:
        raise TimeoutError

    [unchecked] = feel_check(
        caps, alignment, client="K", meter=lambda *_a: None, concept_id="k1", call=broken
    )
    assert "could not run" in unchecked.detail  # flagged for a person, never silently passed
