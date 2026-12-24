"""ADR-0011: a candidate becomes active only with its eval run on record."""

import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import delete

from athena.db.tables import PromptVersion
from athena.prompts import promote as pr
from athena.prompts.registry import parse

FILE = """---
name: toy.say
version: "{version}"
status: candidate
tier: T2
output_schema: Say
inputs: [x]
eval_suite: toy
owner: cchacons
---
Say {{{{ word }}}}.
"""


def _golden(tmp: Path, cases: tuple[str, ...] = ("a",)) -> Path:
    for c in cases:
        (tmp / "golden" / "toy" / c).mkdir(parents=True, exist_ok=True)
        (tmp / "golden" / "toy" / c / "case.yaml").write_text(f"id: {c}\n")
    return tmp / "golden"


def _promote(tmp: Path, report: Path, judged: Path | None = None, **kw: Any) -> Any:
    return pr.promote("toy.say", report, judged, golden=_golden(tmp), **kw)


def _root(tmp: Path, version: str = "1.0") -> Path:
    (tmp / "toy").mkdir()
    (tmp / "toy" / "say.md").write_text(FILE.format(version=version))
    return tmp


def _report(
    tmp: Path, ref: str = "toy.say@1.0", passed: bool = True, only_case: str | None = None, cases: str = "a"
) -> Path:
    p = tmp / "toy-20261108.json"
    results = [{"case": c, "passed": passed, "prompt": ref} for c in cases.split(",")]
    p.write_text(json.dumps({"suite": "toy", "only_case": only_case, "results": results}))
    return p


def test_a_measured_first_version_is_promoted_and_recorded(tmp_path: Path) -> None:
    root = _root(tmp_path)
    prompt, score = _promote(tmp_path, _report(tmp_path), root=root, write=True, today=date(2026, 11, 8))
    assert score == {"suite": "toy", "passed": 1, "cases": 1}
    after = parse((root / "toy" / "say.md").read_text(), expected_name="toy.say")
    assert after.status == "active" and after.body == prompt.body  # the text never changes
    assert after.meta["eval_run"] == "toy-20261108.json" and after.meta["promoted_on"] == date(2026, 11, 8)
    assert after.meta["eval_score"]["passed"] == 1


def test_promotion_is_refused_without_the_evidence(tmp_path: Path) -> None:
    root = _root(tmp_path)
    with pytest.raises(pr.PromotionRefused, match="no case in the report was run with"):
        _promote(tmp_path, _report(tmp_path, ref="toy.say@0.9"), root=root)
    with pytest.raises(pr.PromotionRefused, match="cases failed"):
        _promote(tmp_path, _report(tmp_path, passed=False), root=root)
    assert "status: candidate" in (root / "toy" / "say.md").read_text()


def _judgement(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "suite": "toy",
        "candidate_report": "reports/toy-20261108.json",
        "baseline_report": "reports/toy-20261101.json",
        "candidate_prompts": ["toy.say@1.1"],
        "baseline_prompts": ["toy.say@1.0"],
        "cases": 1,
        "non_inferior": True,
        "win_rate": 0.6,
        "needed": 0.5,
    }
    return base | over


def test_a_replacing_version_needs_a_non_inferior_judgement(tmp_path: Path) -> None:
    root = _root(tmp_path, "1.1")
    report = _report(tmp_path, "toy.say@1.1")
    with pytest.raises(pr.PromotionRefused, match="pairwise judgement"):
        _promote(tmp_path, report, root=root)
    judged = tmp_path / "j.json"
    judged.write_text(json.dumps(_judgement(non_inferior=False, win_rate=0.3)))
    with pytest.raises(pr.PromotionRefused, match="preferred the earlier"):
        _promote(tmp_path, report, judged, root=root)
    judged.write_text(json.dumps(_judgement()))
    _prompt, score = _promote(tmp_path, report, judged, root=root, write=True)
    assert score["win_rate"] == 0.6


@pytest.mark.parametrize(
    ("over", "message"),
    [
        ({"candidate_report": "reports/toy-other.json"}, "different candidate report"),
        ({"suite": "other"}, "for the other suite"),
        ({"candidate_prompts": ["toy.say@1.2"]}, "did not judge"),
        ({"baseline_prompts": []}, "not an earlier version"),
        ({"baseline_prompts": ["toy.say@1.1"]}, "not an earlier version"),  # the report against itself
        ({"baseline_prompts": ["toy.other@1.0"]}, "not an earlier version"),
        ({"cases": 1}, "judge them all"),  # the suite below has two cases
    ],
)
def test_a_judgement_must_be_about_this_report_and_the_version_it_replaces(
    tmp_path: Path, over: dict[str, Any], message: str
) -> None:
    root = _root(tmp_path, "1.1")
    report = _report(tmp_path, "toy.say@1.1", cases="a,b")
    judged = tmp_path / "j.json"
    judged.write_text(json.dumps(_judgement(**{"cases": 2, **over})))
    golden = _golden(tmp_path, ("a", "b"))
    with pytest.raises(pr.PromotionRefused, match=message):
        pr.promote("toy.say", report, judged, root=root, golden=golden)
    judged.write_text(json.dumps(_judgement(cases=2)))
    assert pr.promote("toy.say", report, judged, root=root, golden=golden)[1]["win_rate"] == 0.6


def test_every_case_of_the_suite_must_be_in_the_report(tmp_path: Path) -> None:
    root = _root(tmp_path)
    golden = _golden(tmp_path, ("a", "b", "c"))
    with pytest.raises(pr.PromotionRefused, match=r"does not cover every case.*1 of 3.*b, c"):
        pr.promote("toy.say", _report(tmp_path), root=root, golden=golden)
    _prompt, score = pr.promote("toy.say", _report(tmp_path, cases="a,b,c"), root=root, golden=golden)
    assert score["cases"] == 3


def test_a_report_narrowed_to_one_case_is_never_enough(tmp_path: Path) -> None:
    root = _root(tmp_path)
    with pytest.raises(pr.PromotionRefused, match="--case a"):
        _promote(tmp_path, _report(tmp_path, only_case="a"), root=root)


def test_the_report_must_be_from_the_prompts_own_suite(tmp_path: Path) -> None:
    root = _root(tmp_path)
    report = _report(tmp_path)
    report.write_text(report.read_text().replace('"toy"', '"other"'))
    with pytest.raises(pr.PromotionRefused, match="measured by the toy suite"):
        _promote(tmp_path, report, root=root)


def test_deploy_sync_stores_the_eval_run_with_the_version(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from athena.db.engine import get_sessionmaker
    from athena.prompts import sync
    from athena.prompts.registry import load_all

    root = _root(tmp_path)
    _promote(tmp_path, _report(tmp_path), root=root, write=True, today=date(2026, 11, 8))
    monkeypatch.setattr(sync, "load_all", lambda: load_all(root))
    with get_sessionmaker().begin() as s:
        s.execute(delete(PromptVersion).where(PromptVersion.name == "toy.say"))
        assert sync.sync(s) == (["toy.say@1.0"], [])
    try:
        with get_sessionmaker()() as s:
            row = s.get(PromptVersion, ("toy.say", "1.0"))
            assert row is not None and row.status == "active"
            assert row.eval_run_id == "toy-20261108.json"
            assert row.eval_score == {"suite": "toy", "passed": 1, "cases": 1}
            assert row.promoted_at is not None and row.promoted_at.date() == date(2026, 11, 8)
    finally:
        with get_sessionmaker().begin() as s:
            s.execute(delete(PromptVersion).where(PromptVersion.name == "toy.say"))
