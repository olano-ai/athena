"""Pairwise LLM judge and human spot-check for eval runs (ADR-0011, run on demand per ADR-0076).

    python -m athena.evals.judge compare <suite> <baseline report> <candidate report> [--costlier] [--spend]
    python -m athena.evals.judge review <judgement>
    python -m athena.evals.judge agreement <judgement>

``compare`` asks a judge, case by case, which of two runs' outputs is better against the suite's
written rubric (``evals/golden/<suite>/rubric.md``). The two outputs are shown in random order, and
the judge comes from another model family than the generator where the route has one. The candidate
is non-inferior when its win rate (ties count half) is at least 50 %, or 55 % when it costs more.

A tenth of the judgements (at least one) is set aside for a person: ``review`` shows each pair in
the order the judge saw it and asks which is better; ``agreement`` reports how often the person and
the judge agreed, to keep the judge calibrated.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field

from athena.evals.run import golden_dir, load_cases
from athena.llm.routing import Route, Routing

STEP = "eval.judge"
JUDGE_USD_PER_CASE = 0.02  # rough: two outputs and a rubric on the T2 route (checked 2026-11-08)
MAX_OUTPUT_CHARS = 8000
MAX_INPUT_CHARS = 12000
SPOT_SHARE = 0.10

Pick = Literal["first", "second", "tie"]
Winner = Literal["candidate", "baseline", "tie"]


class PairwiseVerdict(BaseModel):
    better: Pick
    reasons: str = Field(max_length=600)


def rubric(suite: str, root: Path | None = None) -> str:
    path = (root or golden_dir()) / suite / "rubric.md"
    if not path.exists():
        raise FileNotFoundError(f"no rubric for {suite}: write {path} first")
    return path.read_text(encoding="utf-8").strip()


def case_inputs(suite: str, case: dict[str, Any], folder: Path) -> str:
    """What the step was given, so the judge can check the answers against it."""
    inputs = case.get("inputs", {})
    if suite == "brief_extract":
        from athena.evals.run import attachment

        parts = [str(inputs.get("text", ""))]
        for name in inputs.get("files", []):
            doc = attachment(folder / name)
            parts.append(f"[{doc.filename}]\n" + "\n".join(text for _ref, text in doc.segments))
        return "\n\n".join(p for p in parts if p.strip())[:MAX_INPUT_CHARS]
    shown = yaml.safe_dump(inputs, sort_keys=False)
    if "truth" in case:  # a synthetic case (social_reel): what the material really contains
        shown += "\nWhat the material actually contains:\n" + yaml.safe_dump(case["truth"], sort_keys=False)
    return shown[:MAX_INPUT_CHARS]


def judge_routing(generator_families: set[str], routing: Routing | None = None) -> Routing:
    """The T2 route with models outside the generator's families first (ADR-0011)."""
    from athena.llm.routing import get_routing

    base = routing or get_routing()
    route = base.route(STEP, "T2")
    models = sorted(route.models, key=lambda m: m.family in generator_families)
    tiers = dict(base.tiers)
    tiers["T2"] = Route(primary=models[0], fallbacks=models[1:], reasoning=route.reasoning)
    return Routing(tiers=tiers, broken=base.broken)


def _outputs(report: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {r["case"]: r for r in report.get("results", []) if r.get("output") is not None}


def _show(output: Any) -> str:
    return json.dumps(output, ensure_ascii=False, indent=1)[:MAX_OUTPUT_CHARS]


def pair_text(inputs: str, first: Any, second: Any) -> str:
    from athena.llm import quote_untrusted

    return quote_untrusted(
        f"TASK INPUTS:\n{inputs}\n\nFIRST:\n{_show(first)}\n\nSECOND:\n{_show(second)}",
        source="eval case inputs and two step outputs",
    )


def win_rate(judgements: list[dict[str, Any]]) -> float:
    if not judgements:
        return 0.0
    wins = sum(
        1.0 if j["winner"] == "candidate" else 0.5 if j["winner"] == "tie" else 0.0 for j in judgements
    )
    return wins / len(judgements)


def _winner(pick: Pick, candidate_first: bool) -> Winner:
    if pick == "tie":
        return "tie"
    return "candidate" if (pick == "first") == candidate_first else "baseline"


Judge = Callable[[str, str, Routing], tuple[PairwiseVerdict, str, int]]


def llm_judge(
    system_rubric: str, user: str, routing: Routing, *, step_label: str
) -> tuple[PairwiseVerdict, str, int]:
    """One metered judge call: the verdict, the judge's model ref and its cost in micro-USD."""
    from athena.config import get_settings
    from athena.llm.gateway import call_structured, request_meter
    from athena.prompts.registry import get_prompt

    meter = request_meter(
        tenant_id=uuid.UUID(get_settings().tenant_id),
        workspace_id=None,
        key_prefix=f"eval-judge:{uuid.uuid4()}",
    )
    result = call_structured(
        PairwiseVerdict,
        step=STEP,
        prompt=get_prompt(STEP),
        system_values={"step": step_label, "rubric": system_rubric},
        user=user,
        meter=meter,
        max_output_tokens=500,
        routing=routing,
    )
    return result.value, result.model.ref, result.cost_usd_micros


def compare(
    suite: str,
    baseline: dict[str, Any],
    candidate: dict[str, Any],
    *,
    costlier: bool = False,
    seed: int | None = None,
    root: Path | None = None,
    judge: Judge | None = None,
    routing: Routing | None = None,
) -> dict[str, Any]:
    """Judge every case both reports have an output for. Returns the judgement report."""
    seed = seed if seed is not None else random.SystemRandom().randrange(2**31)
    rng = random.Random(seed)
    text = rubric(suite, root)
    old, new = _outputs(baseline), _outputs(candidate)
    shared = [c for c in old if c in new]
    if not shared:
        raise ValueError("the two reports have no case with a recorded output in common")
    families = {r.get("family", "") for r in (*old.values(), *new.values())} - {""}
    route = judge_routing(families, routing)
    step_label = suite.replace("_", ".")
    folders = {c["id"]: (c, f) for c, f in load_cases(suite, root)}

    def default(r: str, u: str, rt: Routing) -> tuple[PairwiseVerdict, str, int]:
        return llm_judge(r, u, rt, step_label=step_label)

    call = judge or default
    judgements: list[dict[str, Any]] = []
    for case_id in shared:
        case, folder = folders.get(case_id, ({"inputs": {}}, Path(".")))
        candidate_first = rng.random() < 0.5
        a, b = new[case_id]["output"], old[case_id]["output"]
        first, second = (a, b) if candidate_first else (b, a)
        verdict, model, cost = call(text, pair_text(case_inputs(suite, case, folder), first, second), route)
        judgements.append(
            {
                "case": case_id,
                "candidate_first": candidate_first,
                "pick": verdict.better,
                "winner": _winner(verdict.better, candidate_first),
                "reasons": verdict.reasons,
                "judge_model": model,
                "cost_usd_micros": cost,
            }
        )
    spot = rng.sample([j["case"] for j in judgements], max(1, math.ceil(len(judgements) * SPOT_SHARE)))
    rate = win_rate(judgements)
    needed = 0.55 if costlier else 0.50
    return {
        "suite": suite,
        "seed": seed,
        "baseline_prompts": sorted({r.get("prompt", "") for r in old.values()} - {""}),
        "candidate_prompts": sorted({r.get("prompt", "") for r in new.values()} - {""}),
        "generator_families": sorted(families),
        "cases": len(judgements),
        "win_rate": round(rate, 3),
        "needed": needed,
        "non_inferior": rate >= needed,
        "cost_usd_micros": sum(j["cost_usd_micros"] for j in judgements),
        "judgements": judgements,
        "spot_check": [{"case": c, "human": None} for c in spot],
    }


def agreement(judgement: dict[str, Any]) -> tuple[int, int]:
    """(agreed, answered) over the spot-check items a person has answered."""
    by_case = {j["case"]: j for j in judgement["judgements"]}
    answered = [s for s in judgement["spot_check"] if s.get("human") in ("first", "second", "tie")]
    agreed = sum(by_case[s["case"]]["pick"] == s["human"] for s in answered)
    return agreed, len(answered)


def review(
    path: Path,
    baseline: dict[str, Any],
    candidate: dict[str, Any],
    *,
    ask: Callable[[str], str] = input,
    say: Callable[[str], None] = print,
    root: Path | None = None,
) -> tuple[int, int]:
    """Ask a person about each unanswered spot-check pair, in the order the judge saw it; saves as it goes."""
    report = json.loads(path.read_text())
    suite = report["suite"]
    by_case = {j["case"]: j for j in report["judgements"]}
    old, new = _outputs(baseline), _outputs(candidate)
    folders = {c["id"]: (c, f) for c, f in load_cases(suite, root)}
    say(f"Rubric for {suite}:\n{rubric(suite, root)}\n")
    for item in report["spot_check"]:
        if item.get("human"):
            continue
        j = by_case[item["case"]]
        a, b = new[item["case"]]["output"], old[item["case"]]["output"]
        first, second = (a, b) if j["candidate_first"] else (b, a)
        case, folder = folders.get(item["case"], ({"inputs": {}}, Path(".")))
        say(f"=== {item['case']} ===\nTASK INPUTS:\n{case_inputs(suite, case, folder)}\n")
        say(f"FIRST:\n{_show(first)}\n\nSECOND:\n{_show(second)}\n")
        answer = ""
        while answer not in ("first", "second", "tie", "skip"):
            raw = ask("Which is better? 1 (first), 2 (second), t (tie) or s (skip): ").strip().lower()
            answer = {"1": "first", "2": "second", "t": "tie", "s": "skip"}.get(raw, raw)
        if answer != "skip":
            item["human"] = answer
            path.write_text(json.dumps(report, indent=2))
    return agreement(report)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m athena.evals.judge", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("compare", help="judge a candidate run against a baseline run, pairwise")
    c.add_argument("suite")
    c.add_argument("baseline", type=Path)
    c.add_argument("candidate", type=Path)
    c.add_argument("--costlier", action="store_true", help="the candidate costs more: needs a 55 %% win rate")
    c.add_argument("--seed", type=int)
    c.add_argument("--spend", action="store_true", help="allow the judge's real, metered calls")
    r = sub.add_parser("review", help="answer the spot-check pairs yourself")
    r.add_argument("judgement", type=Path)
    a = sub.add_parser("agreement", help="how often the spot-checks agreed with the judge")
    a.add_argument("judgement", type=Path)
    args = parser.parse_args(argv)

    if args.cmd == "compare":
        baseline, candidate = json.loads(args.baseline.read_text()), json.loads(args.candidate.read_text())
        shared = set(_outputs(baseline)) & set(_outputs(candidate))
        if not shared:
            print("the two reports have no case with a recorded output in common", file=sys.stderr)
            return 2
        if not args.spend:
            print(
                f"the judge makes real, metered calls: {len(shared)} case(s), about "
                f"${JUDGE_USD_PER_CASE * len(shared):.2f}. Run again with --spend to go ahead.",
                file=sys.stderr,
            )
            return 3
        report = compare(args.suite, baseline, candidate, costlier=args.costlier, seed=args.seed)
        report["baseline_report"], report["candidate_report"] = str(args.baseline), str(args.candidate)
        out = golden_dir().parent / "reports" / f"{args.suite}-judge-{time.strftime('%Y%m%d-%H%M%S')}.json"
        out.parent.mkdir(exist_ok=True)
        out.write_text(json.dumps(report, indent=2))
        for j in report["judgements"]:
            print(f"  {j['winner']:>9}  {j['case']}  {j['reasons']}")
        verdict = "non-inferior" if report["non_inferior"] else "REGRESSES"
        print(
            f"{args.suite}: candidate win rate {report['win_rate']:.0%} "
            f"(needs {report['needed']:.0%}) → {verdict}; "
            f"${report['cost_usd_micros'] / 1e6:.3f}; {len(report['spot_check'])} pair(s) to spot-check: "
            f"python -m athena.evals.judge review {out}"
        )
        return 0 if report["non_inferior"] else 1

    report = json.loads(args.judgement.read_text())
    if args.cmd == "review":
        baseline = json.loads(Path(report["baseline_report"]).read_text())
        candidate = json.loads(Path(report["candidate_report"]).read_text())
        agreed, answered = review(args.judgement, baseline, candidate)
    else:
        agreed, answered = agreement(report)
    if not answered:
        print("no spot-check answered yet")
        return 0
    print(f"agreement with the judge: {agreed} of {answered} ({agreed / answered:.0%})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
