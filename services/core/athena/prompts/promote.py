"""Promote a candidate prompt to ``active`` with its eval run on record (ADR-0011).

    python -m athena.prompts.promote <name> <suite report> [<judgement>] [--write]

A prompt is promoted only when a report from its eval suite shows it was the version measured
(each case records ``name@version``), the report covers every case the suite has (a run narrowed with
``--case`` is never enough), every case passed, and, for a version that replaces an earlier one
(anything past 1.0), a pairwise judgement (``python -m athena.evals.judge compare``) says it is
non-inferior to the run it replaces. The judgement must be about this report (its candidate report is
the one given, same suite, this prompt as the candidate, an earlier version of it as the baseline)
and cover every case. The command prints what it found; with ``--write`` it
edits the prompt's front-matter: ``status: active`` plus ``eval_run``, ``eval_score`` and
``promoted_on``. Deploys sync those into ``prompt_version`` (``eval_run_id``, ``eval_score``,
``promoted_at``), so any artifact's prompt can be traced to the run that cleared it.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path
from typing import Any

from athena.evals.run import load_cases
from athena.prompts.registry import (
    Prompt,
    PromptError,
    name_for,
    parse,
    parse_version,
    prompts_dir,
)


class PromotionRefused(Exception):
    pass


def check(
    prompt: Prompt,
    report: dict[str, Any],
    judgement: dict[str, Any] | None,
    *,
    report_name: str,
    suite_cases: list[str],
) -> dict[str, Any]:
    """The evidence for promoting ``prompt``, or PromotionRefused saying what is missing.

    ``report_name`` is the report's file name and ``suite_cases`` the ids of every case in its suite.
    """
    if prompt.status != "candidate":
        raise PromotionRefused(f"{prompt.ref} is {prompt.status}; only a candidate is promoted")
    results = report.get("results", [])
    if not results:
        raise PromotionRefused("the report has no cases")
    suite = report.get("suite")
    wanted = prompt.meta.get("eval_suite")
    if wanted and wanted != "none" and suite != wanted:
        raise PromotionRefused(
            f"{prompt.ref} is measured by the {wanted} suite, but the report is for {suite}"
        )
    if report.get("only_case"):
        raise PromotionRefused(
            f"the report was run with --case {report['only_case']}, so it covers one case; run all"
        )
    if not suite_cases:
        raise PromotionRefused(f"the {suite} suite has no cases to check the report against")
    measured = [r for r in results if r.get("prompt") == prompt.ref]
    if not measured:
        seen = sorted({str(r.get("prompt", "?")) for r in results})
        raise PromotionRefused(f"no case in the report was run with {prompt.ref}; it records {seen}")
    unmeasured = sorted(set(suite_cases) - {str(r.get("case")) for r in measured})
    if unmeasured:
        raise PromotionRefused(
            f"the report does not cover every case of the {suite} suite "
            f"({len(measured)} of {len(suite_cases)}); missing: {', '.join(unmeasured)}"
        )
    failed = [r["case"] for r in measured if not r.get("passed")]
    if failed:
        raise PromotionRefused(f"cases failed: {', '.join(failed)}")
    score: dict[str, Any] = {"suite": report.get("suite"), "passed": len(measured), "cases": len(measured)}
    if prompt.version != "1.0":
        if judgement is None:
            raise PromotionRefused(
                f"{prompt.ref} replaces an earlier version: add a pairwise judgement against that run "
                "(python -m athena.evals.judge compare)"
            )
        _check_judgement(prompt, judgement, report_name, str(suite), len(suite_cases))
        if not judgement.get("non_inferior"):
            raise PromotionRefused(
                f"the judge preferred the earlier version: win rate {judgement.get('win_rate')} "
                f"(needs {judgement.get('needed')})"
            )
        score["win_rate"] = judgement["win_rate"]
    elif judgement is not None:
        score["win_rate"] = judgement.get("win_rate")
    return score


def _older(version: str, prompt: Prompt) -> bool:
    try:
        return parse_version(version) < parse_version(prompt.version)
    except PromptError:
        return False


def _check_judgement(
    prompt: Prompt, judgement: dict[str, Any], report_name: str, suite: str, n_cases: int
) -> None:
    """The judgement must be about this report, this suite, and this prompt against an earlier version."""
    if Path(str(judgement.get("candidate_report", ""))).name != report_name:
        raise PromotionRefused(
            f"the judgement is of a different candidate report ({judgement.get('candidate_report')}), "
            f"not {report_name}"
        )
    if judgement.get("suite") != suite:
        raise PromotionRefused(f"the judgement is for the {judgement.get('suite')} suite, not {suite}")
    if prompt.ref not in judgement.get("candidate_prompts", []):
        raise PromotionRefused(f"the judgement did not judge {prompt.ref}")
    earlier = [
        b
        for b in judgement.get("baseline_prompts", [])
        if b.partition("@")[0] == prompt.name and _older(b.partition("@")[2], prompt)
    ]
    if not earlier:
        raise PromotionRefused(
            f"the judgement's baseline is {judgement.get('baseline_prompts') or 'empty'}, not an earlier "
            f"version of {prompt.name}; compare against the run it replaces"
        )
    if int(judgement.get("cases", 0)) < n_cases:
        raise PromotionRefused(
            f"the judgement covers {judgement.get('cases', 0)} of the suite's {n_cases} cases; judge them all"
        )


def promoted_text(text: str, *, eval_run: str, score: dict[str, Any], today: date) -> str:
    head, sep, body = text[4:].partition("\n---\n")
    if not sep:
        raise PromptError("front-matter is not closed with ---")
    head = re.sub(r"(?m)^status:.*$", "status: active", head, count=1)
    head = re.sub(r"(?m)^(eval_run|eval_score|promoted_on):.*\n?", "", head).rstrip("\n")
    extra = [
        f"eval_run: {eval_run}",
        f"eval_score: {json.dumps(score, separators=(', ', ': '))}",
        f"promoted_on: {today.isoformat()}",
    ]
    return "---\n" + head + "\n" + "\n".join(extra) + "\n---\n" + body


def promote(
    name: str,
    report_path: Path,
    judgement_path: Path | None = None,
    *,
    root: Path | None = None,
    write: bool = False,
    today: date | None = None,
    golden: Path | None = None,
) -> tuple[Prompt, dict[str, Any]]:
    root = root or prompts_dir()
    skill, _, rest = name.partition(".")
    path = root / skill / f"{rest}.md"
    if not path.exists():
        raise PromotionRefused(f"no prompt named {name}")
    text = path.read_text(encoding="utf-8")
    prompt = parse(text, expected_name=name_for(path, root))
    report = json.loads(report_path.read_text())
    judgement = json.loads(judgement_path.read_text()) if judgement_path else None
    suite_cases = [str(c["id"]) for c, _ in load_cases(str(report.get("suite")), golden)]
    score = check(prompt, report, judgement, report_name=report_path.name, suite_cases=suite_cases)
    if write:
        path.write_text(
            promoted_text(text, eval_run=report_path.name, score=score, today=today or date.today())
        )
    return prompt, score


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m athena.prompts.promote", description=__doc__)
    parser.add_argument("name")
    parser.add_argument("report", type=Path)
    parser.add_argument("judgement", type=Path, nargs="?")
    parser.add_argument("--write", action="store_true", help="edit the prompt file's front-matter")
    args = parser.parse_args(argv)
    try:
        prompt, score = promote(args.name, args.report, args.judgement, write=args.write)
    except (PromotionRefused, PromptError, OSError, ValueError) as exc:
        print(f"not promoted: {exc}", file=sys.stderr)
        return 1
    verb = "promoted" if args.write else "can be promoted (add --write to record it)"
    print(f"{prompt.ref} {verb}: {json.dumps(score)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
