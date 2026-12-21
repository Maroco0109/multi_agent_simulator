from dataclasses import replace

import pytest

from mas_sandbox.core.models import Position
from mas_sandbox.core.observation import build_observation, public_rules_from
from mas_sandbox.rl.ppo_memory import WIDTH, Memory
from mas_sandbox.rl.transfer import TINY, layout
from mas_sandbox.scenarios.config import load_scenario_config
from mas_sandbox.scenarios.resource_race import generate_world


def view(x, y, target=24):
    cfg = layout(load_scenario_config(TINY), 0, target, 12)
    spec, state = generate_world(cfg, 1)
    agent = replace(state.agents[0], position=Position(x, y))
    return build_observation(
        spec, replace(state, agents=(agent,)), spec.agent_ids[0], public_rules_from(spec, 10, 20)
    )


@pytest.mark.parametrize("mode", WIDTH)
def test_unseen_exit_does_not_leak(mode):
    left = Memory(mode).features(view(0, 0, 20))
    right = Memory(mode).features(view(0, 0, 24))
    assert left == right == [0.0] * WIDTH[mode]


def test_offset_uses_last_seen_exit_only_and_updates_with_movement():
    memory = Memory("offset")
    assert memory.features(view(4, 4)) == [1, 0, 0]
    assert memory.features(view(1, 3)) == [1, 0.75, 0.25]
    assert memory.features(view(1, 3, 20)) == [1, -0.25, 0.25]


def test_visited_patch_is_agent_relative_and_private():
    first, second = Memory("visits"), Memory("visits")
    assert sum(first.features(view(3, 4))[3:]) == 0
    moved = first.features(view(2, 4))
    assert moved[3 + 3 * 7 + 4] == 1 and sum(moved[3:]) == 1
    assert first.features(view(3, 4))[3 + 24] == 1
    assert second.features(view(0, 0)) == [0.0] * 52
    assert second.exit_position is None
    assert Memory("seen").features(view(4, 4)) == [1]


def test_none_keeps_no_history_and_invalid_mode_fails():
    memory = Memory("none")
    assert memory.features(view(4, 4)) == []
    assert memory.exit_position is None and not memory.visited
    with pytest.raises(ValueError):
        Memory("typo")
