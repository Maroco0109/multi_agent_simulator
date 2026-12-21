from dataclasses import replace

import pytest

from mas_sandbox.core.actions import Action
from mas_sandbox.core.models import Direction, Position
from mas_sandbox.core.observation import AgentView, build_observation, public_rules_from
from mas_sandbox.rl.hybrid import Mode, ReturnRule
from mas_sandbox.rl.transfer import TINY, layout
from mas_sandbox.scenarios.config import load_scenario_config
from mas_sandbox.scenarios.resource_race import generate_world


def view(x):
    cfg = layout(load_scenario_config(TINY), 0, 3, 12)
    spec, state = generate_world(cfg, 42)
    agent = replace(state.agents[0], position=Position(x, 0))
    return build_observation(
        spec, replace(state, agents=(agent,)), spec.agent_ids[0], public_rules_from(spec, 10, 20)
    )


WAIT = Action.wait()
EAST = Action.move(Direction.E)


def test_extract_only_on_exit():
    assert ReturnRule(Mode.PURE).decide(view(3), WAIT) == (WAIT, None)
    rule = ReturnRule(Mode.EXTRACT)
    assert rule.decide(view(2), WAIT) == (WAIT, None)
    assert rule.decide(view(3), WAIT) == (Action.extract(), "on_exit")
    with pytest.raises(ValueError):
        rule.decide(view(2), Action.extract())


@pytest.mark.parametrize(
    ("inventory", "energy", "tick", "reason"),
    [(3, 30, 1, "loot"), (0, 8, 1, "energy"), (0, 30, 33, "deadline")],
)
def test_conditional_threshold_and_latch(inventory, energy, tick, reason):
    rule = ReturnRule(Mode.CONDITIONAL)
    obs = view(1)
    safe = replace(obs, tick=32, self_state=replace(obs.self_state, inventory=2, energy=9))
    assert rule.decide(safe, WAIT) == (WAIT, None)
    urgent = replace(
        obs, tick=tick, self_state=replace(obs.self_state, inventory=inventory, energy=energy)
    )
    assert rule.decide(urgent, WAIT) == (EAST, reason)
    assert rule.decide(view(0), WAIT) == (EAST, reason)
    assert rule.decide(view(3), WAIT) == (Action.extract(), reason)


def test_rush_uses_only_known_unoccupied_routes():
    rule = ReturnRule(Mode.RUSH)
    assert rule.decide(view(0), WAIT) == (WAIT, None)
    blocked = replace(view(1), visible_agents=(AgentView("other", Position(3, 0)),))
    assert rule.decide(blocked, WAIT) == (WAIT, None)
    assert rule.decide(view(0), WAIT) == (EAST, "known_exit")
