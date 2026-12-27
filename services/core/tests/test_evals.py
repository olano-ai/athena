from pathlib import Path

import pytest

from athena.evals.graders import exact_match, fields_present, quotes_verbatim
from athena.evals.run import run


def test_graders() -> None:
    assert fields_present({"a": "x", "b": ""}, ["a", "b"]).score == 0.5
    assert exact_match({"a": 1}, {"a": 1}).passed
    assert quotes_verbatim(["tart  hamper"], "the pineapple Tart hamper is $58").passed
    assert not quotes_verbatim(["free delivery"], "the pineapple tart hamper is $58").passed


def test_the_smoke_suite_runs_over_the_golden_folder() -> None:
    report = run("smoke")
    assert report["cases"] == 1 and report["passed"] == 1


def test_delta_e2000_matches_the_published_test_data() -> None:
    from athena.evals.graders import _lab, colour_close, delta_e2000  # pyright: ignore[reportPrivateUsage]

    # Sharma, Wu and Dalal (2005), pairs 1, 7 and 17.
    assert round(delta_e2000((50, 2.6772, -79.7751), (50, 0, -82.7485)), 4) == 2.0425
    assert round(delta_e2000((50, 0, 0), (50, -1, 2)), 4) == 2.3669
    assert round(delta_e2000((50, 2.5, 0), (73, 25, -18)), 4) == 27.1492
    assert round(_lab("#ffffff")[0], 1) == 100.0
    assert colour_close("#b5452b", "#b6462c", name="primary").passed
    assert not colour_close("#b5452b", "#2b6cb5", name="primary").passed


def test_every_golden_site_has_a_labelled_brand_case() -> None:
    """ADR-0011: the owner's golden-set sites, each with the labels the brand_interpret grader reads."""
    import re

    import yaml

    from athena.evals.run import golden_dir, load_cases

    sites = yaml.safe_load((golden_dir() / "sites.yaml").read_text(encoding="utf-8"))["sites"]
    cases = {c["id"]: c for c, _ in load_cases("brand_interpret")}
    assert len(sites) >= 10 and {s["id"] for s in sites} == set(cases)
    for s in sites:
        c = cases[s["id"]]
        assert c["inputs"]["url"] == s["url"] and s["url"].startswith("https://")
        labels = c["labels"]
        assert re.fullmatch(r"#[0-9a-f]{6}", labels["primary"]), s["id"]
        assert re.fullmatch(r"#[0-9a-f]{6}", labels["secondary"]), s["id"]
        assert labels["logo"] and labels["heading_font"] and labels["body_font"], s["id"]


def test_paid_suites_never_start_without_spend(capsys: pytest.CaptureFixture[str]) -> None:
    """CI runs pytest only; a paid suite refuses to start unless a person passes --spend (ADR-0011)."""
    from athena.evals.run import main

    assert main(["brand_interpret"]) == 3
    assert "about $3.00" in capsys.readouterr().err  # ten sites, priced before anything is spent
    assert main(["brand_interpret", "--case", "marha"]) == 3
    assert main(["brand_interpret", "--case", "no-such-site"]) == 2


def test_neutral_labels_count_in_a_neutral_role_and_font_names_are_normalised() -> None:
    from athena.evals.graders import colour_in_role, font_name, is_neutral

    assert is_neutral("#ffffff") and is_neutral("#121212") and is_neutral("#f3eee7")
    assert not is_neutral("#6b2329") and not is_neutral("#b4be9c")
    palette = {"primary": ["#6b2329"], "secondary": ["#c79a5b"], "background": ["#f4efe8"]}
    # A cream label is found as the background colour, and says so.
    cream = colour_in_role(palette, "secondary", "#f3eee7", name="secondary_colour")
    assert cream.passed and "as a neutral role" in cream.detail
    # A coloured label must be the colour in its own role, not any colour in the kit.
    assert not colour_in_role(palette, "secondary", "#6b2329", name="secondary_colour").passed
    assert colour_in_role(palette, "primary", "#6b2329", name="primary_colour").passed
    assert not colour_in_role({}, "primary", "#6b2329", name="primary_colour").passed
    assert font_name("assistant-v2") == "assistant" and font_name("'PT Serif'") == "pt serif"
    assert font_name("Source Sans 3") == "source sans 3"


def test_brief_cases_cover_each_attachment_type_and_every_file_reads() -> None:
    """ADR-0054: the golden set has briefs as PDF, PowerPoint, Word and a forwarded email, and each
    frozen attachment reads into text the way staff uploads do (no AI call)."""
    from athena.evals.run import attachment, load_cases

    kinds: set[str] = set()
    for case, folder in load_cases("brief_extract"):
        assert {"fields", "absent", "question_mentions"} <= set(case["expected"]), case["id"]
        for name in case["inputs"].get("files", []):
            up = attachment(folder / name)
            text = " ".join(t for _ref, t in up.segments)
            assert len(text.split()) > 20, (case["id"], name)
            kinds.add(name.rsplit(".", 1)[-1])
    assert {"pdf", "pptx", "docx", "eml"} <= kinds


def test_the_social_reel_suite_grades_a_watched_reel_and_fails_a_cover_only_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ADR-0061: the synthetic reels have known words and scene starts; a breakdown that saw every
    scene passes, one written from the cover alone does not. No model is called here."""
    from types import SimpleNamespace

    from athena.evals.run import load_cases
    from athena.evals.run import run as run_suite
    from athena.schemas.brand import ReelBreakdownDraft
    from athena.steps import social

    truths = {c["inputs"]["competitor"]: c["truth"] for c, _ in load_cases("social_reel")}
    assert len(truths) >= 6

    def watched(**kw: object) -> tuple[SimpleNamespace, bool]:
        t = truths[str(kw["competitor"])]
        starts = t["scene_starts"] + [t["seconds"]]
        draft = ReelBreakdownDraft(
            hook_text=t["hook_text"],
            on_screen_text=t["on_screen_text"][:10],
            scenes=[
                {"at": f"{a}-{b} s", "what": "a scene"} for a, b in zip(starts, starts[1:], strict=False)
            ],
            voiceover="No voiceover; the reel is silent.",
            adaptations=["A", "B"],
        )
        assert kw["cover"] and str(kw["material"]).startswith("Caption: ")
        assert kw["video"] is not None  # social.reel 2.0 watches the reel (takes_video)
        result = SimpleNamespace(
            value=draft, model=SimpleNamespace(family="gemini"), prompt_ref="social.reel@2.0"
        )
        return result, True

    monkeypatch.setattr(social, "break_down_reel", watched)
    report = run_suite("social_reel")
    assert report["passed"] == report["cases"], [r for r in report["results"] if not r["passed"]]
    assert report["results"][0]["prompt"] == "social.reel@2.0"  # kept for the pairwise judge

    def cover_only(**kw: object) -> tuple[SimpleNamespace, bool]:
        t = truths[str(kw["competitor"])]
        draft = ReelBreakdownDraft(
            hook_text=t["hook_text"], on_screen_text=[t["hook_text"]], adaptations=["A", "B"]
        )
        result = SimpleNamespace(
            value=draft, model=SimpleNamespace(family="gemini"), prompt_ref="social.reel@1.0"
        )
        return result, False

    monkeypatch.setattr(social, "break_down_reel", cover_only)
    report = run_suite("social_reel")
    assert report["passed"] == 0
    assert all(
        not next(g for g in r["grades"] if g["name"] == "on_screen_text")["passed"] for r in report["results"]
    )


def test_the_social_reel_suite_never_spends_without_being_asked(capsys: pytest.CaptureFixture[str]) -> None:
    from athena.evals.run import main

    assert main(["social_reel"]) == 3
    assert "about $0.12" in capsys.readouterr().err


def test_the_plan_concepts_suite_checks_every_slot_and_reel_proposals(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ADR-0038: frozen batches; a plan that covers every slot with real photos and no invented
    numbers passes those graders, and today's planner, which cannot propose a reel, fails reel_proposed.
    ADR-0061: a post the client should film fails until its frames are marked film."""
    from types import SimpleNamespace

    from athena.evals.run import load_cases
    from athena.evals.run import run as run_suite
    from athena.schemas.planning import Concept, FrameBrief
    from athena.steps import planning

    cases = load_cases("plan_concepts")
    assert len(cases) >= 5
    for case, _ in cases:
        ids = {s["id"] for s in case["inputs"]["slots"]}
        exp = case["expected"]
        assert set(exp["reel_slots"]) | set(exp["no_reel_slots"]) == ids
        assert all(
            s["channel"] == "instagram_story" for s in case["inputs"]["slots"] if s["id"] in exp["reel_slots"]
        )

    def plan(batch: list, **kw: object) -> tuple[list[Concept], SimpleNamespace]:  # type: ignore[type-arg]
        concepts = [
            Concept(
                id=s.id,
                slot_id=s.id,
                date=s.date,
                channel=s.channel,
                ratios=s.ratios,
                hook=s.theme[:100],
                angle="Why this post.",
                format="carousel",
                frames=[
                    FrameBrief(headline="One", visual_note="a"),
                    FrameBrief(headline="Two", visual_note="b"),
                ],
            )
            for s in batch
        ]
        return concepts, SimpleNamespace(model=SimpleNamespace(family="gpt"), prompt_ref="plan.concepts@1.0")

    monkeypatch.setattr(planning, "plan_batch", plan)
    report = run_suite("plan_concepts")
    assert report["passed"] == 0  # no reel and no shot list is proposed yet
    by_case = {c["id"]: c["expected"] for c, _ in cases}
    for r in report["results"]:
        grades = {g["name"]: g["passed"] for g in r["grades"]}
        exp = by_case[r["case"]]
        assert grades["every_slot"] and grades["photo_ids_real"] and grades["no_numbers_invented"], r
        assert grades["reel_proposed"] == (not exp["reel_slots"]) and grades["no_reel_elsewhere"]
        assert grades["film_where_expected"] == (not exp["film_slots"]) and grades["no_film_elsewhere"]
    assert report["results"][0]["prompt"] == "plan.concepts@1.0"

    reel_themes = {
        s["theme"] for c, _ in cases for s in c["inputs"]["slots"] if s["id"] in c["expected"]["reel_slots"]
    }
    film_themes = {
        s["theme"] for c, _ in cases for s in c["inputs"]["slots"] if s["id"] in c["expected"]["film_slots"]
    }

    def plan_reels(batch: list, **kw: object) -> tuple[list[Concept], SimpleNamespace]:  # type: ignore[type-arg]
        concepts, result = plan(batch, **kw)
        themes = {s.id: s.theme for s in batch}
        out = []
        for c in concepts:
            update: dict[str, object] = {"reel": themes[c.slot_id] in reel_themes}
            if themes[c.slot_id] in film_themes:
                update["frames"] = [f.model_copy(update={"media": "film"}) for f in c.frames]
            out.append(c.model_copy(update=update))
        return out, result

    monkeypatch.setattr(planning, "plan_batch", plan_reels)
    report = run_suite("plan_concepts")
    assert report["passed"] == report["cases"], [r for r in report["results"] if not r["passed"]]


def test_the_plan_concepts_suite_never_spends_without_being_asked(capsys: pytest.CaptureFixture[str]) -> None:
    from athena.evals.run import main

    assert main(["plan_concepts"]) == 3
    assert "about $0.90" in capsys.readouterr().err


def test_an_overloaded_provider_is_waited_out_but_other_failures_stop_the_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A case every model refused with 503, 429 or a timeout is tried again after long pauses, within
    one budget for the run; any other failure stops the run at once."""
    from athena.evals import run as runner
    from athena.evals.graders import Grade
    from athena.llm.gateway import AllModelsFailed

    (tmp_path / "flaky" / "c1").mkdir(parents=True)
    (tmp_path / "flaky" / "c1" / "case.yaml").write_text("id: c1\n")
    faults = [
        "m: Google Gemini: 503 (This model is currently experiencing high demand.) after 3 attempts"
    ] * 2

    def flaky(case: dict, folder: Path) -> list[Grade]:  # type: ignore[type-arg]
        if faults:
            raise AllModelsFailed(faults.pop())
        return [Grade("ok", True, 1.0, "")]

    monkeypatch.setitem(runner.SUITES, "flaky", flaky)
    slept: list[float] = []
    report = runner.run("flaky", root=tmp_path, sleep=slept.append)
    assert report["passed"] == 1 and slept == [60.0, 120.0]

    faults[:] = ["m: no google_ai key is set"]
    with pytest.raises(AllModelsFailed):
        runner.run("flaky", root=tmp_path, sleep=slept.append)

    # The breaker the refusals opened is waited out too, and every pause comes out of one budget.
    faults[:] = ["m: skipped while its circuit breaker is open"] + ["m: timed out after 3 attempts"] * 9
    slept.clear()
    with pytest.raises(AllModelsFailed):
        runner.run("flaky", root=tmp_path, sleep=slept.append)
    assert slept == list(runner.PATIENT_WAITS) and sum(slept) <= runner.PATIENCE_BUDGET


def test_once_a_provider_pushes_back_later_cases_start_a_minute_apart(tmp_path: Path) -> None:
    from athena.evals import run as runner
    from athena.evals.graders import Grade
    from athena.llm.gateway import AllModelsFailed

    for cid in ("a", "b", "c"):
        (tmp_path / "paced" / cid).mkdir(parents=True)
        (tmp_path / "paced" / cid / "case.yaml").write_text(f"id: {cid}\n")
    faults = ["m: 429 (You exceeded your current quota)"]

    def paced(case: dict, folder: Path) -> list[Grade]:  # type: ignore[type-arg]
        if case["id"] == "a" and faults:
            raise AllModelsFailed(faults.pop())
        return [Grade("ok", True, 1.0, "")]

    runner.SUITES["paced"] = paced
    try:
        slept: list[float] = []
        report = runner.run("paced", root=tmp_path, sleep=slept.append)
    finally:
        del runner.SUITES["paced"]
    assert report["passed"] == 3 and slept == [60.0, runner.PACE, runner.PACE]
    # A run the provider never pushed back on does not wait at all.
    slept.clear()
    runner.SUITES["paced"] = paced
    try:
        runner.run("paced", root=tmp_path, sleep=slept.append)
    finally:
        del runner.SUITES["paced"]
    assert slept == []


def test_caption_length_grader() -> None:
    from athena.evals.graders import caption_length

    assert caption_length("short #one", "instagram_feed").passed
    assert caption_length("x" * 2200, "instagram_feed").passed
    assert not caption_length("x" * 2201, "instagram_feed").passed
    assert caption_length("#tag " * 30, "instagram_reel").passed
    assert not caption_length("#tag " * 31, "instagram_reel").passed
    assert not caption_length("hi", "myspace").passed
