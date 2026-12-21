from collections import Counter

import pytest

from mas_sandbox.core.models import TileType
from mas_sandbox.rl.curriculum import Progress, advance, contract, restore, save
from mas_sandbox.rl.curriculum_maps import SIZES, build_maps, canonical
from mas_sandbox.rl.qlearning import QLearner, episode
from mas_sandbox.rl.splits import generate
from mas_sandbox.rl.transfer import TINY, layouts
from mas_sandbox.scenarios.config import load_scenario_config
from mas_sandbox.scenarios.maps import distances_from


@pytest.fixture(scope="module")
def stages():
    return build_maps()


def test_promotion_requires_two_consecutive_checks():
    p = Progress()
    assert not p.check(17, 20)
    assert not p.check(16, 20)
    assert not p.check(17, 20)
    assert p.check(17, 20)
    assert p.level == 2 and p.streak == 0


def test_maps_are_disjoint_and_solvable(stages):
    old = generate(load_scenario_config(TINY))
    seen = {canonical(5, e.cells) for e in old.train + old.validation + old.final}
    seen.update(canonical(5, (a, b, c)) for _, a, b, c in layouts())
    for level, (stage, (size, count, hold)) in enumerate(zip(stages, SIZES, strict=True), 1):
        assert [len(stage.training), len(stage.gate), len(stage.audit)] == [count, hold, hold]
        for group in (stage.training, stage.gate, stage.audit):
            counts = Counter()
            for cfg in group:
                parsed = cfg.parsed_map
                assert parsed.grid.width == parsed.grid.height == size
                a = parsed.start_of(1)
                b = parsed.exit_candidates[0]
                assert distances_from(parsed.grid, a)[b] + 1 <= cfg.rules.initial_energy
                walls = [
                    y * size + x
                    for y, row in enumerate(parsed.grid.tiles)
                    for x, t in enumerate(row)
                    if t == TileType.WALL
                ]
                counts[len(walls)] += 1
                key = canonical(size, (a.y * size + a.x, b.y * size + b.x, *walls))
                assert key not in seen
                seen.add(key)
                if level == 2:
                    assert a.x == a.y == 0
            if level >= 4:
                assert counts == {n: len(group) // 4 for n in range(4)}
            else:
                assert counts == {0: len(group)}


@pytest.mark.parametrize("mixed", [True, False])
def test_exact_cap_and_resume(stages, tmp_path, mixed):
    model = QLearner(seed=11, version=4)
    state = Progress(streak=1)
    signature = contract(stages, 11, "mixed" if mixed else "staged")
    advance(model, state, stages, mixed, 101, 313)
    path = tmp_path / "q.json"
    save(path, model, state, signature)
    copy, progress = restore(path, signature)
    with pytest.raises(ValueError):
        restore(path, "other")
    for learner, p in [(model, state), (copy, progress)]:
        advance(learner, p, stages, mixed, 313, 313)
    assert copy == model and progress == state
    assert sum(state.spent) == state.ticks == 313
    if not mixed:
        assert state.spent[0] == 313


def test_cutoff_bootstraps_without_marking_terminal(stages, monkeypatch):
    model = QLearner(version=4)
    done = []
    monkeypatch.setattr(model, "update", lambda o, a, r, n, terminal: done.append(terminal))
    cfg = stages[0].training[0]
    assert episode(cfg, model, 5, training=True, training_budget=(99, 100))["ticks"] == 1
    assert done == [False]
