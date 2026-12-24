"""ADR-0011's pairwise judge and human spot-check, with a fake judge (no model call)."""

import json
from datetime import date
from pathlib import Path
from typing import Any

from athena.evals import judge as j
from athena.evals.run import SUITES, record, run
from athena.llm.routing import ModelRef, Route, Routing


def _model(provider: str, family: str) -> ModelRef:
    return ModelRef(
        provider=provider,
        model_id=f"{family}-1",
        usd_per_mtok_in=1,
        usd_per_mtok_out=1,
        checked=date(2026, 11, 8),
        family=family,
    )


ROUTING = Routing(
    tiers={"T2": Route(primary=_model("anthropic", "claude"), fallbacks=[_model("openai", "gpt")])}
)


def _golden(tmp: Path, n: int = 10) -> Path:
    (tmp / "toy").mkdir()
    (tmp / "toy" / "rubric.md").write_text("Prefer the answer marked good.")
    for i in range(n):
        d = tmp / "toy" / f"c{i}"
        d.mkdir()
        d.joinpath("case.yaml").write_text(f"id: c{i}\ninputs: {{text: brief {i}}}\n")
    return tmp


def _report(tmp: Path, word: str, n: int = 10) -> dict[str, Any]:
    return {
        "suite": "toy",
        "results": [
            {"case": f"c{i}", "output": {"answer": word}, "family": "claude", "prompt": f"toy@{word}"}
            for i in range(n)
        ],
    }


def _prefers_good(_rubric: str, user: str, _routing: Routing) -> tuple[j.PairwiseVerdict, str, int]:
    first = user.index("FIRST:")
    second = user.index("SECOND:")
    good = user.index('"good"')
    pick = "first" if first < good < second else "second"
    return j.PairwiseVerdict(better=pick, reasons="the good one"), "fake/judge", 10


def test_positions_are_randomised_and_mapped_back(tmp_path: Path) -> None:
    root = _golden(tmp_path)
    out = j.compare(
        "toy",
        _report(tmp_path, "bad"),
        _report(tmp_path, "good"),
        seed=7,
        root=root,
        judge=_prefers_good,
        routing=ROUTING,
    )
    assert {x["candidate_first"] for x in out["judgements"]} == {True, False}
    assert all(x["winner"] == "candidate" for x in out["judgements"])
    assert out["win_rate"] == 1.0 and out["non_inferior"] and out["cost_usd_micros"] == 100
    assert out["candidate_prompts"] == ["toy@good"] and out["baseline_prompts"] == ["toy@bad"]
    assert len(out["spot_check"]) == 1  # a tenth of ten


def test_a_worse_candidate_regresses_and_costlier_needs_55(tmp_path: Path) -> None:
    root = _golden(tmp_path)
    worse = j.compare(
        "toy",
        _report(tmp_path, "good"),
        _report(tmp_path, "bad"),
        seed=1,
        root=root,
        judge=_prefers_good,
        routing=ROUTING,
    )
    assert worse["win_rate"] == 0.0 and not worse["non_inferior"]

    def tie(*_: Any) -> tuple[j.PairwiseVerdict, str, int]:
        return j.PairwiseVerdict(better="tie", reasons="same"), "fake/judge", 0

    even = j.compare(
        "toy", _report(tmp_path, "a"), _report(tmp_path, "b"), seed=1, root=root, judge=tie, routing=ROUTING
    )
    assert even["win_rate"] == 0.5 and even["non_inferior"]
    dearer = j.compare(
        "toy",
        _report(tmp_path, "a"),
        _report(tmp_path, "b"),
        costlier=True,
        seed=1,
        root=root,
        judge=tie,
        routing=ROUTING,
    )
    assert dearer["needed"] == 0.55 and not dearer["non_inferior"]


def test_the_judge_comes_from_another_family_than_the_generator() -> None:
    assert j.judge_routing({"claude"}, ROUTING).route("eval.judge", "T2").primary.family == "gpt"
    assert j.judge_routing({"gpt"}, ROUTING).route("eval.judge", "T2").primary.family == "claude"
    # Only one family in the route: it is still used.
    one = Routing(tiers={"T2": Route(primary=_model("anthropic", "claude"))})
    assert j.judge_routing({"claude"}, one).route("eval.judge", "T2").primary.family == "claude"


def test_a_person_spot_checks_and_agreement_is_tracked(tmp_path: Path) -> None:
    root = _golden(tmp_path)
    base, cand = _report(tmp_path, "bad"), _report(tmp_path, "good")
    out = j.compare("toy", base, cand, seed=3, root=root, judge=_prefers_good, routing=ROUTING)
    path = tmp_path / "judgement.json"
    path.write_text(json.dumps(out))
    item = out["judgements"][[x["case"] for x in out["judgements"]].index(out["spot_check"][0]["case"])]
    shown: list[str] = []
    # The person sees the pair in the judge's order and agrees with the judge.
    answer = "1" if item["pick"] == "first" else "2"
    agreed, answered = j.review(path, base, cand, ask=lambda _q: answer, say=shown.append, root=root)
    assert (agreed, answered) == (1, 1)
    assert json.loads(path.read_text())["spot_check"][0]["human"] == item["pick"]
    assert any("FIRST:" in s for s in shown)
    saved = json.loads(path.read_text())
    saved["spot_check"][0]["human"] = "tie"
    assert j.agreement(saved) == (0, 1)


def test_suites_record_their_output_in_the_report(tmp_path: Path) -> None:
    root = _golden(tmp_path, n=2)

    def toy(case: dict[str, Any], _folder: Path) -> list[Any]:
        record({"echo": case["inputs"]["text"]}, family="claude", prompt="toy@1.0")
        return []

    SUITES["toy"] = toy
    try:
        report = run("toy", root)
        narrowed = run("toy", root, only="c1")
    finally:
        del SUITES["toy"]
    assert report["only_case"] is None and narrowed["only_case"] == "c1"  # promotion refuses the latter
    assert report["results"][0]["output"] == {"echo": "brief 0"}
    assert report["results"][0]["family"] == "claude" and report["results"][0]["prompt"] == "toy@1.0"


def test_compare_asks_for_spend_first(tmp_path: Path) -> None:
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    a.write_text(json.dumps(_report(tmp_path, "x")))
    b.write_text(json.dumps(_report(tmp_path, "y")))
    assert j.main(["compare", "toy", str(a), str(b)]) == 3


def test_the_judge_prompt_and_rubrics_exist() -> None:
    from athena.prompts.registry import get_prompt

    p = get_prompt("eval.judge")
    assert p.tier == "T2"
    for suite in ("brief_extract", "brand_interpret"):
        assert "better" in j.rubric(suite).lower()
