"""Memory updates, hidden information boundary, and Planner reset contracts."""

import pytest

from mas_sandbox.core.actions import Action
from mas_sandbox.core.models import (
    AgentState,
    AgentStatus,
    Direction,
    GridMap,
    Position,
    Resource,
    ResourceType,
    Rules,
    TileType,
    WorldSpec,
    WorldState,
)
from mas_sandbox.core.observation import build_observation, public_rules_from
from mas_sandbox.policies.base import PolicyNotResetError
from mas_sandbox.policies.memory import WorldMemory
from mas_sandbox.policies.planner import PlannerPolicy, StatelessPlanner


def observe(x, resources=None, *, energy=50, inventory=0, rows=("X.........",), others=()):
    tiles = {".": TileType.EMPTY, "#": TileType.WALL, "X": TileType.EXIT}
    grid = GridMap(len(rows[0]), len(rows), tuple(tuple(tiles[c] for c in r) for r in rows))
    agents = [AgentState("me", Position(x, 0), energy, inventory, AgentStatus.ACTIVE)]
    agents += [AgentState(str(i), p, 50, 0, AgentStatus.ACTIVE) for i, p in enumerate(others)]
    spec = WorldSpec(
        grid, Rules(200, 100, 100, 1, 20, 3), tuple(a.agent_id for a in agents), collision_seed=1
    )
    state = WorldState.create(0, agents, resources or {})
    return build_observation(spec, state, "me", public_rules_from(spec, 10, 20))


def test_memory_removes_visible_consumed_resources_retains_unseen():
    memory = WorldMemory()
    resource = Resource(ResourceType.LOOT, 1)
    memory.update(observe(2, {Position(0, 0): resource}))
    memory.update(observe(5))
    assert memory.resources[Position(0, 0)] is ResourceType.LOOT
    assert Position(9, 0) not in memory.tiles
    memory.update(observe(2))
    assert not memory.resources
    assert memory.last_seen[Position(0, 0)] == 1


def test_reset_required_and_bool_parameter():
    with pytest.raises(TypeError):
        PlannerPolicy(memory=1)
    with pytest.raises(PolicyNotResetError):
        PlannerPolicy().decide(observe(2))


def test_memory_return_and_reset():
    policy = PlannerPolicy()
    policy.reset(agent_id="me", seed=7)
    policy.decide(observe(2))
    far = observe(5, {Position(6, 0): Resource(ResourceType.LOOT, 1)}, inventory=3)
    assert policy.decide(far).action == Action.move(Direction.W)
    policy.reset(agent_id="me", seed=7)
    assert policy.decide(far).action == Action.move(Direction.E)


def test_off_discards_old_exit():
    policy = StatelessPlanner()
    policy.reset(agent_id="me", seed=7)
    policy.decide(observe(2))
    far = observe(5, {Position(6, 0): Resource(ResourceType.LOOT, 1)}, inventory=3)
    assert policy.decide(far).action == Action.move(Direction.E)
    assert Position(0, 0) not in policy.world.tiles


def test_blocked_remembered_route_replans():
    policy = PlannerPolicy()
    policy.reset(agent_id="me", seed=7)
    policy.decide(observe(2))
    blocked = observe(
        5, {Position(6, 0): Resource(ResourceType.LOOT, 1)}, inventory=3, others=(Position(4, 0),)
    )
    assert policy.decide(blocked).action == Action.move(Direction.E)


def test_goal_persists_then_updates_when_resource_disappears():
    policy = PlannerPolicy()
    policy.reset(agent_id="me", seed=7)
    loot = Resource(ResourceType.LOOT, 1)
    policy.decide(observe(5, {Position(7, 0): loot}))
    decision = policy.decide(observe(5, {Position(7, 0): loot, Position(4, 0): loot}))
    assert decision.metadata["goal_x"] == 7
    decision = policy.decide(observe(5, {Position(4, 0): loot}))
    assert decision.metadata["goal_x"] == 4


def test_instances_do_not_share_memory():
    a, b = PlannerPolicy(), PlannerPolicy()
    for policy in (a, b):
        policy.reset(agent_id="me", seed=7)
    a.decide(observe(2))
    assert not b.world.tiles
