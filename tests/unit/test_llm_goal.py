from dataclasses import replace
from pathlib import Path

import pytest

from mas_sandbox.core.communication import RadioState
from mas_sandbox.core.cooperation import ReceivedMessage
from mas_sandbox.core.models import Position
from mas_sandbox.policies.llm_goal import Choice, GoalAgent
from mas_sandbox.runner.cooperation import make_team, observe
from mas_sandbox.scenarios.cooperation import CooperationConfig
from mas_sandbox.scenarios.cooperation_maps import parse_world

CONFIG = CooperationConfig()


@pytest.fixture
def view():
    path = Path(__file__).resolve().parents[2] / "configs/maps/cooperation_01.txt"
    spec, initial = parse_world(path.read_text())
    _, limits = make_team("B", CONFIG, spec.seed)
    return observe(spec, initial, RadioState(), limits, ()).views["A"]


def test_hold_cooldown_event_deduplication_and_cap(view):
    agent = GoalAgent(1, CONFIG.bid_ticks, CONFIG.lease_ticks, lambda _: Choice(0, -0.25))
    for tick in range(1, 6):
        assert agent(replace(view, tick=tick)).goal == "EXPLORE"
    assert agent(replace(view, tick=6)).goal == "GATHER"
    for tick in range(7, 22):
        agent(replace(view, tick=tick, cargo=Position(1 + tick % 3, 1)))
    assert [o.tick for o in agent.opportunities] == [1, 7, 12]
    assert agent.opportunities[0].log_probability == -0.25
    assert agent.visits[view.position] == 21


def test_supply_threshold_and_target_loss(view):
    left, right = Position(0, 2), Position(2, 2)
    agent = GoalAgent(1, CONFIG.bid_ticks, CONFIG.lease_ticks, lambda _: Choice(3))
    v = replace(view, cargo=None, supplies=(right, left), energy=26)
    agent(v)
    assert not agent.opportunities
    decision = agent(replace(v, tick=2, energy=25))
    assert decision.target == left
    assert agent.opportunities[0].labels == (0, 3)
    assert agent.opportunities[0].event == "low_energy"
    assert agent(replace(v, tick=3, supplies=())).goal == "EXPLORE"
    assert agent.held is None


def test_report_expires_and_visible_contradiction_is_excluded(view):
    message = ReceivedMessage("C", 1, "DISCOVERY", 1, 1, 2, 3, Position(6, 2))
    agent = GoalAgent(1, CONFIG.bid_ticks, CONFIG.lease_ticks, lambda _: Choice(2))
    v = replace(view, tick=2, cargo=None, inbox=(message,))
    assert agent(v).target == message.target
    assert agent(replace(v, tick=3, inbox=())).goal == "EXPLORE"
    assert agent.held is None
    other = GoalAgent(1, CONFIG.bid_ticks, CONFIG.lease_ticks, lambda _: Choice(2))
    other(replace(v, inbox=(replace(message, target=view.position),)))
    assert not other.opportunities


def test_pair_and_first_eligible_release(view):
    agent = GoalAgent(1, CONFIG.bid_ticks, CONFIG.lease_ticks, lambda _: Choice(2))
    agent(view)
    paired = replace(view, tick=2, partner="B", choices=("CARRY",))
    assert agent(paired).goal == "CARRY"
    assert agent.held is None
    agent(replace(view, tick=3))
    agent(replace(view, tick=6))
    assert [(o.event, o.tick) for o in agent.opportunities] == [("cargo", 1), ("released", 6)]
    agent.finish_tick(active=False, paired=False)
    assert agent.held is None


def timeout(_):
    raise TimeoutError


@pytest.mark.parametrize(
    "selector, counter, error",
    [
        (lambda _: Choice(3), None, "invalid_label"),
        (lambda _: Choice(True), None, "invalid_label"),
        (lambda _: None, None, "invalid_label"),
        (lambda _: Choice(1, float("nan")), None, "invalid_probability"),
        (lambda _: Choice(1, float("-inf")), None, "invalid_probability"),
        (lambda _: Choice(1, 0.01), None, "invalid_probability"),
        (lambda _: Choice(1, False), None, "invalid_probability"),
        (timeout, None, "timeout"),
        (lambda _: pytest.fail("selector called"), lambda _: 513, "prompt_too_long"),
    ],
    ids=[
        "masked",
        "boolean",
        "missing",
        "nan",
        "infinite",
        "positive",
        "bool_probability",
        "timeout",
        "overflow",
    ],
)
def test_errors_fall_back_to_original_decision_once(view, selector, counter, error):
    agent = GoalAgent(1, CONFIG.bid_ticks, CONFIG.lease_ticks, selector, counter)
    team, _ = make_team("B", CONFIG, 1)
    assert agent(view) == team["A"](view)
    assert agent.opportunities[0].fallback == error
    assert agent.held is None
    assert agent.visits == team["A"].visits
    assert agent.waited == team["A"].waited
