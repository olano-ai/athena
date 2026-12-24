#!/usr/bin/env python3
"""Docs checks for CI: relative links resolve, ADR references exist, every ADR is
in the index, every ADR has the template's required sections, and each ADR's
Implementation line matches its index cell and the Progress totals."""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
REQUIRED = [
    "## Context and problem statement", "## Decision drivers", "## Considered options",
    "## Decision outcome", "### Consequences", "### Confirmation",
    "## Pros and cons of the options", "## Revisit triggers",
]

def main() -> int:
    mds = sorted(list(ROOT.glob("*.md")) + list(ROOT.glob("docs/**/*.md")) + list(ROOT.glob("design/**/*.md")))
    adr_files = sorted(ROOT.glob("docs/adr/0*.md"))
    adrs = {p.name[:4] for p in adr_files}
    problems = []
    for p in mds:
        text = p.read_text(encoding="utf-8")
        for m in re.finditer(r"\]\(([^)\s]+)\)", text):
            link = m.group(1)
            if link.startswith(("http://", "https://", "mailto:", "#")):
                continue
            target = link.split("#")[0]
            if target and not (p.parent / target).exists():
                problems.append(f"{p.relative_to(ROOT)}: broken link {link}")
        for m in re.finditer(r"ADR-(\d{4})", text):
            if m.group(1) not in adrs:
                problems.append(f"{p.relative_to(ROOT)}: no such ADR {m.group(0)}")
    index = (ROOT / "docs/adr/README.md").read_text(encoding="utf-8")
    for n in sorted(adrs):
        if f"| [{n}](" not in index:
            problems.append(f"docs/adr/README.md: ADR-{n} missing from the index")
    for p in adr_files:
        text = p.read_text(encoding="utf-8")
        for section in REQUIRED:
            if section not in text:
                problems.append(f"{p.relative_to(ROOT)}: missing section '{section}'")
    problems += check_implementation(index, adr_files)
    for line in problems:
        print(line)
    print(f"checked {len(mds)} Markdown files and {len(adr_files)} ADRs: {len(problems)} problem(s)")
    return 1 if problems else 0

IMPL_LINE = re.compile(r"^> \*\*Implementation:\*\* (.+) \(checked \d{4}-\d{2}-\d{2}; kept in step with the \[ADR index\]\(README\.md#index\)\)$", re.M)
ICONS = {"✅": "Completed", "🟡": "Started", "⛔": "Blocked", "⏸": "Postponed", "⬜": "Not started", "➖": "Superseded"}

def check_implementation(index: str, adr_files: list[pathlib.Path]) -> list[str]:
    """The index's Implementation column, each ADR's line and the Progress table must agree."""
    problems = []
    cells = dict(re.findall(r"^\| \[(\d{4})\](?:.*?\|){4} (.+?) \|$", index, re.M))
    counts = dict.fromkeys(ICONS, 0)
    for p in adr_files:
        n = p.name[:4]
        cell = cells.get(n)
        if cell is None:
            problems.append(f"docs/adr/README.md: ADR-{n} has no Implementation cell")
            continue
        icon = cell.split(" ", 1)[0]
        if icon not in ICONS:
            problems.append(f"docs/adr/README.md: ADR-{n} Implementation starts with an unknown icon {icon!r}")
        else:
            counts[icon] += 1
        lines = IMPL_LINE.findall(p.read_text(encoding="utf-8"))
        if len(lines) != 1:
            problems.append(f"{p.relative_to(ROOT)}: needs exactly one '> **Implementation:** …' line under the title")
        elif lines[0] != cell:
            problems.append(f"{p.relative_to(ROOT)}: Implementation line does not match the index cell")
    in_force = sum(v for k, v in counts.items() if k != "➖")
    for icon, count in counts.items():
        m = re.search(rf"^\| {icon} \| .*? \| (\d+) \| ([^|]+) \|$", index, re.M)
        if not m:
            problems.append(f"docs/adr/README.md: Progress table has no {ICONS[icon]} row")
            continue
        if int(m.group(1)) != count:
            problems.append(f"docs/adr/README.md: Progress says {m.group(1)} {ICONS[icon]}, the index has {count}")
        if icon != "➖" and in_force:
            share = m.group(2).strip()
            if not re.fullmatch(r"\d+ %", share) or abs(int(share[:-2]) - 100 * count / in_force) >= 1.5:
                problems.append(f"docs/adr/README.md: Progress share for {ICONS[icon]} should be about {100 * count / in_force:.0f} %")
    return problems

if __name__ == "__main__":
    sys.exit(main())
