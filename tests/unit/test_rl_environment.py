"""RL boundary checks use the existing scenario and engine rules."""

from dataclasses import replace
from pathlib import Path

import pytest

from mas_sandbox.core.actions import Action
from mas_sandbox.core.models import (
    AgentStatus,
    Position,
    Resource,
    ResourceType,
    TileType,
    WorldState,
)
from mas_sandbox.rl.environment import ACTIONS, RaceEnv, action_mask
from mas_sandbox.scenarios.config import load_scenario_config

CONFIG = Path(__file__).resolve().parents[2] / "configs/resource_race.toml"


def env(*, legacy=False, **overrides):
    return RaceEnv(load_scenario_config(CONFIG, overrides), legacy_timeout=legacy)


def test_reset_mask_and_exact_action_contract():
    e = env()
    with pytest.raises(RuntimeError):
        e.step({})
    obs = e.reset(1000)
    first = e.state
    assert len(ACTIONS) == 7
    for o in obs.values():
        assert {a for a, legal in zip(ACTIONS, action_mask(o), strict=True) if legal} == set(
            o.legal_actions
        )
    with pytest.raises(ValueError):
        e.step({})
    e.step(dict.fromkeys(obs, Action.wait()))
    assert e.reset(1000) == obs
    assert e.state == first


def test_legacy_time_limit_has_bootstrap_view_but_not_termination():
    e = env(legacy=True, **{"scenario.max_ticks": 1})
    obs = e.reset(1000)
    after, rewards, terminated, truncated, scores = e.step(dict.fromkeys(obs, Action.wait()))
    assert not after and not any(terminated.values()) and all(truncated.values())
    assert all(v == 0 for v in rewards.values()) and all(v == 0 for v in scores.values())
    assert set(e.final_observations) == set(obs)
    assert all(o.self_state.energy == 99 for o in e.final_observations.values())
    assert all(a.status is AgentStatus.TIMED_OUT for a in e.state.agents)
    with pytest.raises(RuntimeError):
        e.step({})


def test_exhaustion_is_termination_and_inactive_agent_disappears():
    e = env()
    obs = e.reset(1000)
    first = next(iter(obs))
    e.state = WorldState.create(
        0,
        [replace(a, energy=1) if a.agent_id == first else a for a in e.state.agents],
        e.state.resources,
    )
    after, _, terminated, truncated, _ = e.step(dict.fromkeys(obs, Action.wait()))
    assert terminated[first] and not truncated[first] and first not in after
    _, rewards, _, _, _ = e.step(dict.fromkeys(after, Action.wait()))
    assert first not in rewards


def test_extract_score_and_shaping_are_separate():
    e = env()
    obs = e.reset(1000)
    first = next(iter(obs))
    exit_position = None
    for y, row in enumerate(e.spec.grid.tiles):
        for x, tile in enumerate(row):
            if tile is TileType.EXIT:
                exit_position = Position(x, y)
    assert exit_position is not None
    e.state = WorldState.create(
        0,
        [
            replace(a, position=exit_position, inventory=2) if a.agent_id == first else a
            for a in e.state.agents
        ],
        e.state.resources,
    )
    actions = dict.fromkeys(obs, Action.wait())
    actions[first] = Action.extract()
    after, rewards, terminated, _, scores = e.step(actions)
    assert rewards[first] == scores[first] == 40 and terminated[first] and first not in after

    for shaped, expected in [(False, 0), (True, 1)]:
        e = RaceEnv(load_scenario_config(CONFIG), shaped=shaped)
        obs = e.reset(1000)
        first = next(iter(obs))
        resources = dict(e.state.resources)
        resources[e.state.agent(first).position] = Resource(ResourceType.LOOT, 1)
        e.state = WorldState.create(0, e.state.agents, resources)
        actions = dict.fromkeys(obs, Action.wait())
        actions[first] = Action.collect()
        _, rewards, _, _, scores = e.step(actions)
        assert rewards[first] == expected and scores[first] == 0


def test_truncated_neighbors_stay_visible_in_bootstrap_view():
    e = env(legacy=True, **{"scenario.max_ticks": 1, "vision.radius": 20})
    obs = e.reset(1000)
    e.step(dict.fromkeys(obs, Action.wait()))
    first = next(iter(obs))
    assert obs[first].visible_agents
    assert e.final_observations[first].visible_agents == obs[first].visible_agents


def test_finite_horizon_marks_game_deadline_as_terminal():
    e = env(**{"scenario.max_ticks": 1})
    obs = e.reset(1000)
    _, _, terminal, cutoff, _ = e.step(dict.fromkeys(obs, Action.wait()))
    assert all(terminal.values()) and not any(cutoff.values())
