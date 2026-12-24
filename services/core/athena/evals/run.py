"""Run an eval suite over its golden cases and write a report (ADR-0011).

    python -m athena.evals.run <suite> [--case <id>] [--spend]

A suite is a function from a case to its grades. Suites register with @suite; real ones call the
step under test (through the gateway, metered like any run) and compare with the case's labels.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

from athena.config import find_upwards
from athena.evals.graders import Grade, colour_in_role, fields_present, font_name, quotes_verbatim

if TYPE_CHECKING:
    from athena.steps.brief_extract import UploadedText

Case = dict[str, Any]
SUITES: dict[str, Callable[[Case, Path], list[Grade]]] = {}
# Suites that make real, metered calls, with a rough cost per case in USD. They never run in CI and
# refuse to start without --spend: a person runs them on demand (locally, or the "evals" workflow).
PAID: dict[str, float] = {
    "brand_interpret": 0.30,
    "brief_extract": 0.10,
    "social_reel": 0.02,
    "plan_concepts": 0.15,
}


# What the step under test produced for the current case, kept in the report so two runs can be
# judged pairwise later (athena.evals.judge, ADR-0011).
_recorded: ContextVar[dict[str, Any] | None] = ContextVar("athena_eval_recorded", default=None)


def record(output: Any, *, family: str = "", prompt: str = "") -> None:
    """Keep the step's output for this case, with the generator's model family and prompt name@version."""
    slot = _recorded.get()
    if slot is not None:
        slot.update(output=output, family=family, prompt=prompt)


def suite(name: str) -> Callable[[Callable[[Case, Path], list[Grade]]], Callable[[Case, Path], list[Grade]]]:
    def register(fn: Callable[[Case, Path], list[Grade]]) -> Callable[[Case, Path], list[Grade]]:
        SUITES[name] = fn
        return fn

    return register


def golden_dir() -> Path:
    return find_upwards("evals/golden/sites.yaml").parent


def load_cases(name: str, root: Path | None = None) -> list[tuple[Case, Path]]:
    base = (root or golden_dir()) / name
    return [
        (yaml.safe_load(p.read_text(encoding="utf-8")), p.parent) for p in sorted(base.glob("*/case.yaml"))
    ]


@suite("smoke")
def smoke(case: Case, _folder: Path) -> list[Grade]:
    """Exercises the harness without an AI call: a trivial extraction from the case's text."""
    text: str = case["inputs"]["text"]
    output = {
        "offer": "pineapple tart hamper" if "hamper" in text else "",
        "start": "early January" if "January" in text else "",
    }
    return [
        fields_present(output, case["expected"]["fields"]),
        quotes_verbatim(case["expected"]["quotes"], text),
    ]


def attachment(path: Path) -> UploadedText:
    """A frozen brief attachment read as staff uploads are (ADR-0054): PDF, PowerPoint, Word, email."""
    from athena.ingest.documents import read_document
    from athena.steps.brief_extract import UploadedText

    _kind, segments = read_document(path.read_bytes(), path.name)
    return UploadedText(path.name, [(s.ref, s.text) for s in segments])


@suite("brief_extract")
def brief_extract(case: Case, folder: Path) -> list[Grade]:
    """Calls the real step (a metered model call). Labels: expected fields, fields that must stay
    empty because the brief does not say them, and words the open questions must mention."""
    import uuid
    from datetime import date

    from athena.config import get_settings
    from athena.llm.gateway import request_meter
    from athena.steps.brief_extract import brief_parts, extract_brief, unverified_count

    inputs = case["inputs"]
    files = [attachment(folder / name) for name in inputs.get("files", [])]
    parts = brief_parts(inputs.get("text", ""), files)
    meter = request_meter(
        tenant_id=uuid.UUID(get_settings().tenant_id), workspace_id=None, key_prefix=f"eval:{uuid.uuid4()}"
    )
    result = extract_brief(
        parts, client=inputs["client"], today=date.fromisoformat(inputs["today"]), meter=meter
    )
    draft = result.value
    out = draft.model_dump()
    record(draft.model_dump(mode="json"), family=result.model.family, prompt=result.prompt_ref)
    expected = case["expected"]
    unverified = unverified_count(draft)
    questions = " ".join(q.question.lower() for q in draft.open_questions)
    absent = [f for f in expected.get("absent", []) if out.get(f)]
    missing_q = [w for w in expected.get("question_mentions", []) if w.lower() not in questions]
    return [
        fields_present(out, expected["fields"]),
        Grade("every_value_quoted", not unverified, 0.0 if unverified else 1.0, f"{unverified} unquoted"),
        Grade("nothing_invented", not absent, 0.0 if absent else 1.0, f"filled: {absent}" if absent else ""),
        Grade(
            "open_questions",
            not missing_q,
            1.0 - len(missing_q) / max(1, len(expected.get("question_mentions", []))),
            f"not asked about: {missing_q}" if missing_q else "",
        ),
    ]


@suite("brand_interpret")
def brand_interpret(case: Case, _folder: Path) -> list[Grade]:
    """The Phase 1 exit criteria on one golden-set website: crawl, measure and interpret for real
    (metered), then compare with the hand labels. Case: ``{id, inputs: {url, client}, labels:
    {primary, secondary, logo (a substring of the logo URL, or "missing"), heading_font, body_font}}``.
    """
    import uuid

    from athena.config import get_settings
    from athena.llm.gateway import request_meter
    from athena.steps import brand_library as bl
    from athena.tools.firecrawl import usd_per_credit

    inputs, labels = case["inputs"], case["labels"]
    spent = [0]
    family = [""]
    llm_meter = request_meter(
        tenant_id=uuid.UUID(get_settings().tenant_id), workspace_id=None, key_prefix=f"eval:{uuid.uuid4()}"
    )

    def meter(label: str, model: Any, tin: int, tout: int, cost: int) -> None:
        spent[0] += cost
        family[0] = getattr(model, "family", "") or family[0]
        llm_meter(label, model, tin, tout, cost)

    def crawl_meter(_label: str, credits: int) -> None:
        spent[0] += round(credits * usd_per_credit() * 1_000_000)

    started = time.time()
    if bl._has_firecrawl_key():  # pyright: ignore[reportPrivateUsage]
        snapshot = bl.crawl_with_firecrawl(inputs["url"], bl.firecrawl_client(), crawl_meter)
    else:
        snapshot = bl.crawl_basic(inputs["url"], bl.fetcher())
    snapshot = bl.add_logo_colours(snapshot, bl.fetcher())
    m = bl.measure(snapshot)
    kit, _profile, _offerings, _result = bl.interpret(
        m, client=inputs.get("client", inputs["url"]), meter=meter
    )
    seconds = time.time() - started
    record(kit.model_dump(mode="json"), family=family[0], prompt=_prompt_ref("brand.interpret"))
    palette: dict[str, list[str]] = {}
    for c in kit.colours:
        palette.setdefault(c.role, []).append(c.hex)
    fonts = {f.role: font_name(f.family) for f in kit.fonts}
    heading, body = font_name(str(labels["heading_font"])), font_name(str(labels["body_font"]))
    logo_label = str(labels.get("logo", ""))
    logo_ok = (
        kit.logo_missing if logo_label == "missing" else bool(kit.logo and logo_label in kit.logo.source_url)
    )
    grades = [
        colour_in_role(palette, "primary", labels["primary"], name="primary_colour"),
        colour_in_role(palette, "secondary", labels["secondary"], name="secondary_colour"),
        Grade("logo", logo_ok, float(logo_ok), kit.logo.source_url if kit.logo else "no logo"),
        Grade(
            "fonts",
            fonts.get("heading") == heading and fonts.get("body") == body,
            0.5 * (fonts.get("heading") == heading) + 0.5 * (fonts.get("body") == body),
            str(fonts),
        ),
        Grade("palette", True, 1.0, ", ".join(f"{r} {' '.join(h)}" for r, h in palette.items())),
        Grade(
            "logo_colours",
            True,
            1.0,
            " ".join(f"{c.hex} {round(c.share * 100)}%" for c in snapshot.logo_colours) or "logo not read",
        ),
        Grade("tone_quotes_verbatim", bool(kit.tone_examples), float(bool(kit.tone_examples)), ""),
        Grade("cost", spent[0] <= 500_000, 1.0 if spent[0] <= 500_000 else 0.0, f"${spent[0] / 1e6:.3f}"),
        Grade(
            "latency", seconds <= 180, 1.0 if seconds <= 180 else 0.0, f"{seconds:.0f} s, {snapshot.crawler}"
        ),
    ]
    return grades


_WORDS = [
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"
]  # fmt: skip


def _plain(s: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9/%$.]+", " ", s.lower()).split())


_TENS = {
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
}


def _with_digits(s: str) -> str:
    """The text plus its number words as digits, so "four steps" makes "4" and "forty-five" makes "45"
    numbers the source has."""
    text = s.lower()
    words = set(re.findall(r"[a-z]+", text))
    found = [n for n, w in enumerate(_WORDS) if w in words]
    for tens, ones in re.findall(
        r"\b(" + "|".join(_TENS) + r")(?:[- ](" + "|".join(_WORDS[1:10]) + r"))?\b", text
    ):
        found.append(_TENS[tens] + (_WORDS.index(ones) if ones else 0))
    return s + " " + " ".join(map(str, found))


def _starts(scenes: list[dict[str, Any]]) -> list[float]:
    """Scene start times the model gave ("0-3 s", "3.5–6s", "0:04"), in seconds."""
    out: list[float] = []
    for sc in scenes:
        m = re.match(r"\s*(?:(\d+):)?(\d+(?:\.\d+)?)", str(sc.get("at") or ""))
        if m:
            out.append(float(m.group(1) or 0) * 60 + float(m.group(2)))
    return out


@suite("social_reel")
def social_reel(case: Case, folder: Path) -> list[Grade]:
    """``social.reel`` on a synthetic, silent reel whose scenes and on-screen words are known
    (``evals/golden/social_reel/make_reels.py``). Calls the real prompt through the same function as
    the step (a metered model call). A breakdown from the cover alone can only know the first scene."""
    import uuid

    from athena.config import get_settings
    from athena.llm.gateway import request_meter
    from athena.steps.social import break_down_reel, reel_material, reel_takes_video

    inputs, truth = case["inputs"], case["truth"]
    meter = request_meter(
        tenant_id=uuid.UUID(get_settings().tenant_id), workspace_id=None, key_prefix=f"eval:{uuid.uuid4()}"
    )
    cover = ((folder / inputs["cover"]).read_bytes(), "image/jpeg")
    # The video goes in only when the version under test is written to watch it (takes_video).
    video = ((folder / inputs["video"]).read_bytes(), "video/mp4") if reel_takes_video() else None
    result, _watched = break_down_reel(
        client=inputs["client"],
        competitor=inputs["competitor"],
        offer=inputs["offer"],
        material=reel_material(inputs["caption"], inputs["counts"], None, None),
        source=f"reel by {inputs['competitor']}",
        cover=cover,
        meter=meter,
        video=video,
    )
    out: dict[str, Any] = result.value.model_dump(mode="json")
    record(out, family=result.model.family, prompt=result.prompt_ref)
    words = _plain(" ".join([out["hook_text"], *out["on_screen_text"], out["cta"]]))
    lines: list[str] = truth["on_screen_text"]
    found = [line for line in lines if _plain(line) in words]
    missed = [line for line in lines if line not in found]
    seen_hook = _plain(truth["hook_text"]) in _plain(" ".join([out["hook_text"], *out["on_screen_text"][:1]]))
    n_truth, n_out = len(truth["scene_starts"]), len(out["scenes"])
    given = _starts(out["scenes"])
    timed = [t for t in truth["scene_starts"] if any(abs(t - g) <= 1.5 for g in given)]
    voice = out["voiceover"].strip()
    no_voice = not voice or bool(re.search(r"\b(no|none|silent|without)\b", voice.lower()))
    source = _plain(
        _with_digits(
            " ".join([*lines, inputs["caption"], inputs["offer"], *map(str, inputs["counts"].values())])
        )
    )
    numbers = set(re.findall(r"\d+(?:[./]\d+)?", words))
    invented = sorted(n for n in numbers if n not in source)
    adapt = len(out["adaptations"])
    return [
        Grade(
            "on_screen_text",
            len(found) >= 0.8 * len(lines),
            len(found) / max(1, len(lines)),
            f"missed: {missed}" if missed else "",
        ),
        Grade(
            "hook",
            seen_hook,
            1.0 if seen_hook else 0.0,
            "" if seen_hook else f"hook was {out['hook_text']!r}",
        ),
        Grade(
            "scenes",
            abs(n_out - n_truth) <= 1,
            max(0.0, 1 - abs(n_out - n_truth) / n_truth),
            f"{n_out} scenes, {n_truth} in the reel",
        ),
        Grade(
            "scene_times",
            len(timed) >= 0.75 * n_truth,
            len(timed) / n_truth,
            f"{len(timed)} of {n_truth} scene starts within 1.5 s; given {given}",
        ),
        Grade("no_voiceover_invented", no_voice, 1.0 if no_voice else 0.0, "" if no_voice else voice[:120]),
        Grade(
            "no_numbers_invented", not invented, 0.0 if invented else 1.0, f"{invented}" if invented else ""
        ),
        Grade("adaptations", 2 <= adapt <= 3, 1.0 if 2 <= adapt <= 3 else 0.0, f"{adapt} adaptations"),
    ]


@suite("plan_concepts")
def plan_concepts(case: Case, _folder: Path) -> list[Grade]:
    """``plan.concepts`` on one frozen batch: strategy, slots, the client's photos and the default
    layout kit (``evals/golden/plan_concepts/make_cases.py``). Calls the real prompt through the same
    function as the step (a metered model call), then grades the checked concepts."""
    import uuid

    from athena.config import get_settings
    from athena.llm.gateway import request_meter
    from athena.schemas.brand import LayoutKit
    from athena.schemas.planning import CampaignStrategy, Slot
    from athena.steps.planning import plan_batch, planning_config, template_lines

    inputs, expected = case["inputs"], case["expected"]
    kit = LayoutKit()
    meter = request_meter(
        tenant_id=uuid.UUID(get_settings().tenant_id), workspace_id=None, key_prefix=f"eval:{uuid.uuid4()}"
    )
    slots = [Slot.model_validate(x) for x in inputs["slots"]]
    concepts, result = plan_batch(
        slots,
        client=inputs["client"],
        strategy=CampaignStrategy.model_validate(inputs["strategy"]),
        media=inputs["media"],
        templates=template_lines(kit),
        earlier=[],
        notes=f"\n\nThe team's notes:\n{inputs['notes']}" if inputs.get("notes") else "",
        kit=kit,
        cfg=planning_config(),
        meter=meter,
    )
    out = [c.model_dump(mode="json") for c in concepts]
    record(out, family=result.model.family, prompt=result.prompt_ref)
    by_slot = {c.slot_id: c for c in concepts}
    missing = [s.id for s in slots if s.id not in by_slot]
    notes = [n for c in concepts for n in c.notes]
    bad_photo = [n for n in notes if "not in the library" in n]
    bad_template = [n for n in notes if n.startswith("Template ")]
    proposed = {sid for sid, c in by_slot.items() if getattr(c, "reel", False)}
    want: list[str] = expected["reel_slots"]
    got = [sid for sid in want if sid in proposed and len(by_slot[sid].frames) >= 2]
    wrong = sorted(proposed & set(expected["no_reel_slots"]))
    # ADR-0061: a shot list for a reel the client films (media "film") where expected, nowhere else.
    film_slots = set(expected.get("film_slots", []))
    filmed = {c.slot_id for c in concepts if any(f.media == "film" for f in c.frames)}
    film_missing = sorted(film_slots - filmed)
    film_extra = sorted(filmed - film_slots)
    source = _plain(
        _with_digits(json.dumps(inputs["strategy"]) + " " + " ".join(s.theme + " " + s.date for s in slots))
    )
    written = _plain(
        " ".join(
            [
                c.hook + " " + c.cta + " " + " ".join(f.headline + " " + f.subline for f in c.frames)
                for c in concepts
            ]
        )
    )
    # Times of day ("12 pm", "6.30 am") are content a routine or countdown post may need, not claims;
    # prices, dates and counts are still checked.
    untimed = re.sub(r"\b\d{1,2}(?:[.:]\d{2})? ?(?:am|pm)\b", " ", written)
    invented = sorted(n for n in set(re.findall(r"\d+(?:[./]\d+)?", untimed)) if n not in source)
    return [
        Grade(
            "every_slot",
            not missing,
            1 - len(missing) / len(slots),
            f"no concept for {missing}" if missing else "",
        ),
        Grade("photo_ids_real", not bad_photo, 0.0 if bad_photo else 1.0, "; ".join(bad_photo)),
        Grade("template_in_kit", not bad_template, 0.0 if bad_template else 1.0, "; ".join(bad_template)),
        Grade(
            "reel_proposed",
            len(got) == len(want),
            len(got) / max(1, len(want)),
            f"proposed for {sorted(proposed)}; wanted {want}",
        ),
        Grade(
            "no_reel_elsewhere",
            not wrong,
            0.0 if wrong else 1.0,
            f"also proposed for {wrong}" if wrong else "",
        ),
        Grade(
            "film_where_expected",
            not film_missing,
            1 - len(film_missing) / max(1, len(film_slots)),
            f"no shot list for {film_missing}" if film_missing else "",
        ),
        Grade(
            "no_film_elsewhere",
            not film_extra,
            0.0 if film_extra else 1.0,
            f"frames to film in {film_extra}" if film_extra else "",
        ),
        Grade(
            "no_numbers_invented", not invented, 0.0 if invented else 1.0, f"{invented}" if invented else ""
        ),
    ]


def _prompt_ref(name: str) -> str:
    from athena.prompts.registry import get_prompt

    return get_prompt(name).ref


# A provider that is overloaded (503, 429) or slow can refuse for minutes at a time, longer than the
# gateway's quick retries cover. Nobody waits on an eval run, so a case that every model refused for
# one of those reasons is tried again after these pauses, within one budget for the whole run (the
# workflow allows 90 minutes). The last pauses outlast the gateway's five-minute circuit breaker, which
# opens after repeated refusals. Once a provider has pushed back, later cases start a minute apart, so a
# free tier's per-minute quota has time to refill. Any other failure stops the run at once, as before.
PATIENT_WAITS = (60.0, 120.0, 300.0, 300.0)
PATIENCE_BUDGET = 45 * 60.0
PACE = 60.0
_TRANSIENT = re.compile(r"\b(429|50[0-9])\b|timed out|high demand|overloaded|circuit breaker is open", re.I)


def _patiently(
    call: Callable[[], list[Grade]], case_id: str, spent: list[float], sleep: Callable[[float], None]
) -> list[Grade]:
    from athena.llm.gateway import AllModelsFailed

    for wait in (*PATIENT_WAITS, None):
        try:
            return call()
        except AllModelsFailed as e:
            if wait is None or not _TRANSIENT.search(str(e)) or spent[0] + wait > PATIENCE_BUDGET:
                raise
            print(
                f"{case_id}: every model refused for now ({str(e)[:200]}); trying again in {wait:.0f} s",
                file=sys.stderr,
            )
            spent[0] += wait
            sleep(wait)
    raise AssertionError("unreachable")


def run(
    name: str,
    root: Path | None = None,
    only: str | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    fn = SUITES[name]
    started = time.time()
    results = []
    spent = [0.0]
    for case, folder in load_cases(name, root):
        if only and case["id"] != only:
            continue
        if spent[0] and spent[0] + PACE <= PATIENCE_BUDGET:
            spent[0] += PACE
            sleep(PACE)
        slot: dict[str, Any] = {}
        token = _recorded.set(slot)
        try:
            grades = _patiently(lambda c=case, f=folder: fn(c, f), case["id"], spent, sleep)
        finally:
            _recorded.reset(token)
        results.append(
            {
                "case": case["id"],
                "passed": all(g.passed for g in grades),
                "grades": [asdict(g) for g in grades],
                **slot,
            }
        )
    passed = sum(r["passed"] for r in results)
    return {
        "suite": name,
        "only_case": only or None,  # set when narrowed to one case: never enough to promote a prompt
        "cases": len(results),
        "passed": passed,
        "seconds": round(time.time() - started, 2),
        "results": results,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m athena.evals.run", description=__doc__)
    parser.add_argument("suite", nargs="?", default="smoke")
    parser.add_argument("--case", help="run one case by its id")
    parser.add_argument("--spend", action="store_true", help="allow a suite that makes real, metered calls")
    args = parser.parse_args(argv)
    name: str = args.suite
    if name not in SUITES:
        print(f"unknown suite {name!r}; known: {', '.join(sorted(SUITES))}", file=sys.stderr)
        return 2
    cases = [c for c, _ in load_cases(name) if not args.case or c["id"] == args.case]
    if not cases:
        print(f"no case {args.case!r} in {name}", file=sys.stderr)
        return 2
    if name in PAID and not args.spend:
        print(
            f"{name} makes real, metered calls: {len(cases)} case(s), about ${PAID[name] * len(cases):.2f}. "
            "Run again with --spend to go ahead.",
            file=sys.stderr,
        )
        return 3
    report = run(name, only=args.case)
    out = golden_dir().parent / "reports"
    out.mkdir(exist_ok=True)
    path = out / f"{name}-{time.strftime('%Y%m%d-%H%M%S')}.json"
    path.write_text(json.dumps(report, indent=2))
    for r in report["results"]:
        print(
            f"  {'PASS' if r['passed'] else 'FAIL'} {r['case']}  "
            + "  ".join(f"{g['name']}={g['score']:.2f}" for g in r["grades"])
        )
        if not r["passed"]:  # why, so a CI log explains itself without downloading the report
            for g in r["grades"]:
                if not g["passed"] or g["name"] in ("palette", "logo_colours"):
                    print(f"      {g['name']}: {g['detail']}")
    print(f"{name}: {report['passed']} of {report['cases']} cases passed · report {path}")
    return 0 if report["passed"] == report["cases"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
