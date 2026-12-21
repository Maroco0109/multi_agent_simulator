from mas_sandbox.core.actions import Action
from mas_sandbox.core.models import Direction
from mas_sandbox.core.rng import DeterministicRng
from mas_sandbox.rl.qlearning import action_key, state_key
from mas_sandbox.rl.reward_study import Trace
from tests.unit.test_hybrid import view


def test_trace_records_exit_before_choosing_and_preserves_table():
    obs = view(3)
    table = {state_key(obs, 4): {action_key(Action.move(Direction.W)): 1.0}}
    model = Trace(seed=11, version=4, table=table)
    model.choose(obs, DeterministicRng(2), 0)
    assert model.first_seen == obs.tick
    assert model.first_arrival == obs.tick
    assert table == {state_key(obs, 4): {action_key(Action.move(Direction.W)): 1.0}}
