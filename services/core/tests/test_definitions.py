"""ADR-0002 confirmation: every (state, event) pair is either defined or explicitly illegal."""

from collections import deque

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from athena.orchestration.definitions import (
    CAMPAIGN,
    MACHINES,
    MAX_FIX_ATTEMPTS,
    WORK_ITEM_IMAGE,
    WORK_ITEM_SETTLED,
    IllegalTransition,
    Machine,
    Transition,
    qa_failure_event,
)
from tests import fixture_pipeline  # noqa: F401  (registers the fixture machine)

ALL = sorted(MACHINES.values(), key=lambda m: m.name)


def _reachable(m: Machine, start: str) -> set[str]:
    seen, todo = {start}, deque([start])
    while todo:
        s = todo.popleft()
        for (src, _e), t in m.table.items():
            if src == s and t.to not in seen:
                seen.add(t.to)
                todo.append(t.to)
    return seen


@pytest.mark.parametrize("m", ALL, ids=lambda m: m.name)
def test_every_pair_is_defined_or_illegal(m: Machine) -> None:
    for state in m.states:
        for event in m.events:
            if (state, event) in m.table:
                assert m.next(state, event).to in m.states
            else:
                with pytest.raises(IllegalTransition):
                    m.next(state, event)


@pytest.mark.parametrize("m", ALL, ids=lambda m: m.name)
def test_every_state_is_reachable_and_can_end(m: Machine) -> None:
    assert _reachable(m, m.initial) == set(m.states)
    for s in m.states:
        assert _reachable(m, s) & m.final, f"{m.name}: {s} can never end"


@pytest.mark.parametrize("m", ALL, ids=lambda m: m.name)
def test_final_states_have_no_exits_and_everything_else_can_be_cancelled(m: Machine) -> None:
    for s in m.states:
        if s in m.final:
            assert not m.allowed_events(s)
        else:
            assert m.next(s, "cancel").to == "cancelled"


def test_spending_transitions_are_exactly_the_ones_into_producing() -> None:
    spending = {k for k, t in CAMPAIGN.table.items() if t.budget_checked}
    into_producing = {k for k, t in CAMPAIGN.table.items() if t.to == "producing"}
    assert (
        spending
        == into_producing
        == {
            ("awaiting_gate_1", "gate1_approved"),
            ("awaiting_gate_2", "gate2_revise"),
        }
    )


def test_gates_enqueue_nothing() -> None:
    for (src, _e), t in CAMPAIGN.table.items():
        if t.to.startswith("awaiting_") or t.to in {"brandkit_check", "archived", "completed"}:
            assert t.enqueue == (), (src, t.to)


def test_campaign_happy_path_matches_the_overview_diagram() -> None:
    path = [
        "start", "crawl_ready", "brand_ready", "brandkit_confirmed", "research_ready",
        "aligned", "alignment_confirmed", "directions_ready",
        "direction_picked", "strategy_ready", "calendar_ready", "concepts_ready", "copy_ready", "posts_ready",
        "gate1_approved", "items_settled", "assembled", "export_requested", "export_ready",
    ]  # fmt: skip
    state = CAMPAIGN.initial
    for e in path:
        state = CAMPAIGN.next(state, e).to
    assert state == "completed"


def test_qa_failure_rule() -> None:
    assert qa_failure_event(0, supplied_plate=False) == "qa_fail_retryable"
    assert qa_failure_event(MAX_FIX_ATTEMPTS - 1, supplied_plate=False) == "qa_fail_retryable"
    assert qa_failure_event(MAX_FIX_ATTEMPTS, supplied_plate=False) == "qa_fail_final"
    assert qa_failure_event(0, supplied_plate=True) == "qa_fail_final"
    assert WORK_ITEM_IMAGE.final <= WORK_ITEM_SETTLED


def test_a_final_state_with_an_exit_is_rejected() -> None:
    with pytest.raises(ValueError):
        Machine(name="bad", initial="a", final=frozenset({"z"}), table={("z", "go"): Transition("a")})


@settings(max_examples=300, deadline=None)
@given(data=st.data(), machine=st.sampled_from(ALL))
def test_random_event_sequences_never_leave_the_table(data: st.DataObject, machine: Machine) -> None:
    events = sorted(machine.events)
    state = machine.initial
    for _ in range(40):
        event = data.draw(st.sampled_from(events))
        if (state, event) in machine.table:
            state = machine.next(state, event).to
            assert state in machine.states
        else:
            with pytest.raises(IllegalTransition):
                machine.next(state, event)
        if state in machine.final:
            assert not machine.allowed_events(state)
            break
