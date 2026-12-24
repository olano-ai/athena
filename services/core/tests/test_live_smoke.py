"""The live smoke test (ADR-0025, ADR-0076): manual only, paid only with --spend, never in CI."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from athena.evals import live_smoke
from athena.llm.providers import PROVIDERS, FakeProvider, ProviderFault

WORKFLOWS = Path(__file__).resolve().parents[3] / ".github" / "workflows"


def _triggers(name: str) -> dict[str, object]:
    doc = yaml.safe_load((WORKFLOWS / name).read_text())
    return doc.get(True) or doc["on"]  # YAML reads a bare `on` as the boolean True


def test_the_smoke_workflow_is_manual_only_and_ci_never_runs_it() -> None:
    assert set(_triggers("live-smoke.yml")) == {"workflow_dispatch"}  # no schedule, push or pull request
    ci = (WORKFLOWS / "ci.yml").read_text()
    assert "live_smoke" not in ci and "live-smoke" not in ci and "--spend" not in ci


def test_it_refuses_to_start_without_spend(capsys: pytest.CaptureFixture[str]) -> None:
    assert live_smoke.main([]) == 3
    assert "--spend" in capsys.readouterr().err


def test_a_provider_without_a_key_is_not_set_up_rather_than_failed() -> None:
    check = live_smoke.text_check("anthropic", lambda *_a: None)
    assert check.status == "not_set_up" and check.usd == 0


def test_a_provider_that_answers_is_metered_and_one_that_faults_is_a_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(live_smoke, "_has_key", lambda _p: True)
    metered: list[tuple[str, int]] = []
    saved = PROVIDERS.get("openai")
    try:
        PROVIDERS["openai"] = FakeProvider(['{"word": "hello"}'])
        ok = live_smoke.text_check("openai", lambda label, _m, _i, _o, cost: metered.append((label, cost)))
        assert ok.status == "ok" and metered and metered[0][0] == "smoke:text:openai"
        PROVIDERS["openai"] = FakeProvider([ProviderFault("503 after 3 attempts")])
        bad = live_smoke.text_check("openai", lambda *_a: None)
        assert bad.status == "failed" and "503" in bad.detail
    finally:
        if saved is None:
            PROVIDERS.pop("openai", None)
        else:
            PROVIDERS["openai"] = saved


def test_the_cheapest_model_is_chosen_from_the_catalogue() -> None:
    model = live_smoke.cheapest("openai", "structured")
    assert model is not None and model.provider == "openai"
