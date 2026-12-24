import subprocess
from pathlib import Path

import pytest
from sqlalchemy import select

from athena.db.engine import get_sessionmaker
from athena.db.tables import PromptVersion
from athena.prompts import check, sync
from athena.prompts.registry import PromptError, get_prompt, load_all, parse

HEAD = (
    '---\nname: plan.concepts\nversion: "{v}"\nstatus: active\ntier: T1\n'
    "eval_run: r.json\neval_score: {{suite: x, passed: 1, cases: 1}}\npromoted_on: 2026-11-08\n---\n"
)


def test_the_repository_prompts_load() -> None:
    prompts = load_all()
    assert "meta.repair_output" in prompts
    assert get_prompt("meta.repair_output").placeholders == {"errors", "previous"}


@pytest.mark.parametrize(
    "text, message",
    [
        ("no front-matter", "starts with front-matter"),
        ("---\nname: plan.concepts\nversion: 1.0\nstatus: active\ntier: T1\n---\nx", "quote the version"),
        ('---\nname: plan.concepts\nversion: "1"\nstatus: active\ntier: T1\n---\nx', "MAJOR.MINOR"),
        ('---\nname: plan.concepts\nversion: "1.0"\nstatus: live\ntier: T1\n---\nx', "status"),
        ('---\nname: plan.concepts\nversion: "1.0"\nstatus: active\ntier: T9\n---\nx', "tier"),
        (
            '---\nname: plan.other\nversion: "1.0"\nstatus: active\ntier: T1\n---\nx',
            "does not match its path",
        ),
    ],
)
def test_bad_front_matter_is_rejected(text: str, message: str) -> None:
    with pytest.raises(PromptError, match=message):
        parse(text, expected_name="plan.concepts")


def test_render_needs_exactly_the_placeholders() -> None:
    p = parse(HEAD.format(v="1.0") + "Plan for {{ brand }} in {{city}}.", expected_name="plan.concepts")
    assert p.render(brand="Kampong Crumb", city="Singapore") == "Plan for Kampong Crumb in Singapore.\n"
    with pytest.raises(PromptError, match="missing"):
        p.render(brand="Kampong Crumb")
    with pytest.raises(PromptError, match="unexpected"):
        p.render(brand="a", city="b", extra="c")


def _repo(tmp_path: Path, body: str, version: str) -> Path:
    def git(*a: str) -> None:
        subprocess.run(["git", *a], cwd=tmp_path, check=True, capture_output=True)

    (tmp_path / "prompts" / "plan").mkdir(parents=True)
    (tmp_path / "prompts" / "plan" / "concepts.md").write_text(HEAD.format(v=version) + body)
    git("init", "-q", "-b", "main")
    git("-c", "user.email=t@t", "-c", "user.name=t", "add", ".")
    git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "base")
    git("checkout", "-qb", "change")
    return tmp_path


def _edit(repo: Path, body: str, version: str) -> list[str]:
    (repo / "prompts" / "plan" / "concepts.md").write_text(HEAD.format(v=version) + body)
    return check.problems(repo, "main")


def test_changing_a_prompt_without_a_version_bump_fails(tmp_path: Path) -> None:
    repo = _repo(tmp_path, "Old wording.", "1.0")
    assert _edit(repo, "New wording.", "1.0")
    assert not _edit(repo, "New wording.", "1.1")
    assert not _edit(repo, "Old wording.", "1.0")
    assert _edit(repo, "New wording.", "0.9")


def test_sync_adds_versions_and_refuses_changed_text(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    root = tmp_path / "prompts"
    (root / "plan").mkdir(parents=True)
    f = root / "plan" / "concepts.md"
    monkeypatch.setattr(sync, "load_all", lambda: load_all(root))
    f.write_text(HEAD.format(v="1.0") + "First.")
    with get_sessionmaker().begin() as s:
        s.execute(PromptVersion.__table__.delete().where(PromptVersion.name == "plan.concepts"))
        assert sync.sync(s) == (["plan.concepts@1.0"], [])
        assert sync.sync(s) == ([], [])
    f.write_text(HEAD.format(v="1.0") + "Edited without a bump.")
    with pytest.raises(PromptError, match="bump its version"), get_sessionmaker().begin() as s:
        sync.sync(s)
    f.write_text(HEAD.format(v="1.0").replace("active", "retired") + "First.")
    with get_sessionmaker().begin() as s:
        assert sync.sync(s) == ([], ["plan.concepts@1.0"])
        assert (
            s.scalar(select(PromptVersion.status).where(PromptVersion.name == "plan.concepts")) == "retired"
        )
    # Leave no fake version behind: the real plan.concepts prompt syncs into this database later.
    with get_sessionmaker().begin() as s:
        s.execute(PromptVersion.__table__.delete().where(PromptVersion.name == "plan.concepts"))


def test_default_paths_work_in_a_shallow_container_layout(tmp_path: Path) -> None:
    """In the image the code sits at /app/athena/config.py: only two parents above it."""
    from athena.config import find_upwards

    (tmp_path / "athena").mkdir()
    (tmp_path / "prompts").mkdir()
    (tmp_path / "prompts" / "README.md").write_text("x")
    start = tmp_path / "athena" / "config.py"
    assert find_upwards("prompts/README.md", start) == tmp_path / "prompts" / "README.md"
    assert find_upwards("config/models.yaml", start).name == "models.yaml"  # missing: no crash
    assert find_upwards("x", Path("/config.py")) == Path("/x")


def test_an_active_prompt_without_its_eval_record_fails_the_check(tmp_path: Path) -> None:
    repo = _repo(tmp_path, "Wording.", "1.0")
    path = repo / "prompts" / "plan" / "concepts.md"
    assert not check.problems(repo, "main")
    bare = '---\nname: plan.concepts\nversion: "1.0"\nstatus: active\ntier: T1\n---\nWording.'
    path.write_text(bare)
    assert any("eval_run, eval_score, promoted_on" in f for f in check.problems(repo, "main"))
    path.write_text(bare.replace("active", "candidate"))
    assert not any("eval_run" in f for f in check.problems(repo, "main"))  # a candidate needs no record
    new = repo / "prompts" / "plan" / "other.md"  # nor does a brand-new active prompt get a pass
    new.write_text(bare.replace("plan.concepts", "plan.other"))
    assert sum("plan/other.md" in f and "eval_run" in f for f in check.problems(repo, "main")) == 1


def test_only_the_grandfathered_prompts_are_active_without_a_record() -> None:
    from athena.prompts.registry import load_all

    bare = [
        n
        for n, p in load_all().items()
        if p.status == "active" and not all(f in p.meta for f in check.PROMOTION_FIELDS)
    ]
    assert set(bare) <= check.GRANDFATHERED_ACTIVE
