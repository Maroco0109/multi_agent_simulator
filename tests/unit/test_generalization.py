from collections import Counter
from dataclasses import replace

import pytest

from mas_sandbox.rl import generalization as study
from mas_sandbox.rl.qlearning import QLearner, train
from mas_sandbox.rl.splits import QUOTA, distance, family, generate
from mas_sandbox.rl.transfer import TINY, layouts
from mas_sandbox.scenarios.config import load_scenario_config


@pytest.fixture(scope="module")
def cfg():
    return load_scenario_config(TINY)


@pytest.fixture(scope="module")
def split(cfg):
    return generate(cfg)


def test_group_matches_rotation_and_mirror():
    assert family((0, 23, 12)) == family((4, 15, 12)) == family((4, 21, 12))
    assert distance((0, 2, 1)) == 4


def test_split_is_reproducible_disjoint_and_solvable(cfg, split):
    assert generate(cfg) == split
    used = {family((s, e, w)) for _, s, e, w in layouts()}
    for entries, size in [(split.train, 100), (split.validation, 30), (split.final, 100)]:
        assert len(entries) == size
        assert Counter(e.moves for e in entries) == {k: v * size // 10 for k, v in QUOTA.items()}
        for e in entries:
            assert len(set(e.cells)) == 3
            key = family(e.cells)
            assert key not in used
            used.add(key)
            assert e.moves == distance(e.cells)
            assert e.moves + 1 <= cfg.rules.max_ticks
            assert (e.moves + 1) * cfg.rules.energy_per_tick <= cfg.rules.initial_energy


def test_impossible_budget_rejected(cfg):
    with pytest.raises(ValueError, match="solvable"):
        generate(replace(cfg, rules=replace(cfg.rules, max_ticks=1)))


@pytest.mark.parametrize("version", [2, 4])
def test_resume_across_epoch_boundary(cfg, split, tmp_path, version):
    full = QLearner(version=version)
    part = QLearner(version=version)
    ticks = study.train_varied(cfg, split, full, 109)
    before = study.train_varied(cfg, split, part, 97)
    p = tmp_path / "model.json"
    part.save(p)
    resumed = QLearner.load(p)
    study.measure(resumed, cfg, False)
    assert resumed == part
    assert before + study.train_varied(cfg, split, resumed, 12) == ticks
    assert resumed == full
    changed = replace(split, train=split.train[::-1])
    with pytest.raises(ValueError, match="mismatch"):
        study.train_varied(cfg, changed, resumed, 1)
    with pytest.raises(ValueError, match="mismatch"):
        train(cfg, resumed, 1)


def test_shared_order_covers_every_map_and_excludes_holdout(cfg, split, monkeypatch):
    def order(version):
        seen = []

        def record(config, model, seed, training):
            assert training
            seen.append(config.map_sha256)
            return {"ticks": 1}

        monkeypatch.setattr(study, "episode", record)
        study.train_varied(cfg, split, QLearner(version=version), 200)
        return seen

    expected = {e.digest for e in split.train}
    both = order(2)
    assert both == order(4)
    assert set(both[:100]) == set(both[100:]) == expected
    assert both[:100] != both[100:]
