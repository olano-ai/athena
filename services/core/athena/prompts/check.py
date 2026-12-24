"""CI check: every changed prompt bumps its version, and every active prompt shows its eval run (ADR-0011).

    python -m athena.prompts.check [--base origin/main]

Compares prompts/ with the merge base of HEAD and the base branch. Fails when a prompt's text or
front-matter changed but its version did not go up, when any prompt file does not parse, or when a
prompt is ``status: active`` without ``eval_run``, ``eval_score`` and ``promoted_on`` (promote it with
``python -m athena.prompts.promote``, which refuses without a passing report). This only checks that
the record is present; the promote command is what checks it against a report.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from athena.prompts.registry import PromptError, load_all, name_for, parse, parse_version

PROMOTION_FIELDS = ("eval_run", "eval_score", "promoted_on")
# Active before the promotion rule existed: a utility prompt that no eval suite measures
# (eval_suite: none). A change to it still needs a version bump. Do not add to this list: promote.
GRANDFATHERED_ACTIVE = frozenset({"meta.repair_output"})


def _git(*args: str, cwd: Path) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


def problems(repo: Path, base: str) -> list[str]:
    root = repo / "prompts"
    try:
        current = load_all(root)
    except PromptError as exc:
        return [str(exc)]
    found: list[str] = []
    for name, prompt in sorted(current.items()):
        if prompt.status != "active" or name in GRANDFATHERED_ACTIVE:
            continue
        missing = [f for f in PROMOTION_FIELDS if f not in prompt.meta]
        if missing:
            rel = (root / Path(*name.split(".", 1)).with_suffix(".md")).relative_to(repo).as_posix()
            found.append(
                f"{rel}: is active but has no {', '.join(missing)}; promote it with "
                "python -m athena.prompts.promote, or leave it a candidate"
            )
    merge_base = _git("merge-base", "HEAD", base, cwd=repo).strip()
    for name, prompt in sorted(current.items()):
        path = root / Path(*name.split(".", 1)).with_suffix(".md")
        rel = path.relative_to(repo).as_posix()
        try:
            old_text = _git("show", f"{merge_base}:{rel}", cwd=repo)
        except subprocess.CalledProcessError:
            continue  # a new prompt: any valid version is fine
        try:
            old = parse(old_text, expected_name=name_for(path, root))
        except PromptError:
            continue  # the old file did not parse; the new one does
        if (old.body, old.meta | {"version": None, "status": None}) == (
            prompt.body,
            prompt.meta | {"version": None, "status": None},
        ):
            continue  # only the version or status changed (promotion, retirement)
        if parse_version(prompt.version) <= parse_version(old.version):
            found.append(
                f"{rel}: changed but its version is still {prompt.version} (was {old.version}); bump it"
            )
    return found


def main() -> int:
    base = sys.argv[sys.argv.index("--base") + 1] if "--base" in sys.argv else "origin/main"
    repo = Path(_git("rev-parse", "--show-toplevel", cwd=Path.cwd()).strip())
    found = problems(repo, base)
    for p in found:
        print(f"prompt check: {p}", file=sys.stderr)
    print(f"prompt check: {len(found)} problem(s)")
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
