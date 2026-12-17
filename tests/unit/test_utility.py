"""Utility 선택, 관측 한계와 상태 초기화."""

import pytest

from mas_sandbox.core.actions import Action
from mas_sandbox.core.models import Direction, Position
from mas_sandbox.policies.base import PolicyNotResetError
from mas_sandbox.policies.utility import UtilityPolicy
from tests.unit.test_policies import LOOT, SUPPLY, me_at, observe


def ready(**params: int) -> UtilityPolicy:
    policy = UtilityPolicy(**params)
    policy.reset(agent_id="me", seed=1)
    return policy


def test_requires_reset_and_checks_weights() -> None:
    with pytest.raises(PolicyNotResetError):
        UtilityPolicy().decide(observe(me_at(1, 1)))
    with pytest.raises(TypeError):
        UtilityPolicy(value_weight=True)
    with pytest.raises(ValueError):
        UtilityPolicy(contention_weight=-1)


def test_energy_changes_supply_value() -> None:
    resources = {Position(1, 0): SUPPLY, Position(3, 0): LOOT}
    assert ready().decide(observe(me_at(2, 0, energy=100), resources)).action == Action.move(
        Direction.E
    )
    assert ready().decide(observe(me_at(2, 0, energy=15), resources)).action == Action.move(
        Direction.W
    )


def test_inventory_makes_extraction_valuable() -> None:
    view = observe(me_at(1, 0, energy=90, inventory=3), {Position(2, 0): LOOT}, rows=["X...."])
    assert ready().decide(view).action == Action.move(Direction.W)
    assert (
        ready().decide(observe(me_at(0, 0, inventory=3), rows=["X...."])).action == Action.extract()
    )


def test_contention_penalty_and_unreachable_target() -> None:
    resources = {Position(1, 1): LOOT, Position(3, 1): LOOT}
    view = observe(me_at(2, 1), resources, others=[Position(1, 0)])
    assert ready(contention_weight=0).decide(view).action == Action.move(Direction.W)
    assert ready().decide(view).action == Action.move(Direction.E)
    blocked = observe(me_at(2, 1), resources, others=[Position(1, 1)])
    assert ready().decide(blocked).action == Action.move(Direction.E)


def test_no_resource_memory_and_reset_reproduces_wandering() -> None:
    policy = ready()
    empty = observe(me_at(10, 10))
    first = [policy.decide(empty).action for _ in range(10)]
    policy.decide(observe(me_at(2, 0), {Position(3, 0): LOOT}))
    policy.reset(agent_id="me", seed=1)
    assert [policy.decide(empty).action for _ in range(10)] == first


@pytest.mark.parametrize("on_exit", [True, False])
def test_last_energy_can_extract_or_refuel_before_tick_cost(on_exit):
    from dataclasses import replace

    resources = {} if on_exit else {Position(0, 0): SUPPLY}
    obs = observe(
        me_at(0, 0, energy=1, inventory=3), resources, rows=["X..." if on_exit else "...."]
    )
    obs = replace(obs, public_rules=replace(obs.public_rules, energy_per_tick=2))
    assert ready().decide(obs).action == (Action.extract() if on_exit else Action.collect())
