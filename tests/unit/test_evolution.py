import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from mas_sandbox.rl import evolution as evo


def test_paired_initial_population_and_genetic_bounds():
    for seed in (11, 22, 33):
        group = evo.population(seed, 0, "random", [], {})
        assert group[0] == evo.DEFAULT
        scores = {g: evo.Result(30, 1, 2, 1, 3) for g in group}
        for method in evo.METHODS:
            assert evo.population(seed, 0, method, [], {}) == group
            next_group = evo.population(seed, 1, method, group[:5], scores)
            assert len(set(next_group)) == 20
            if method != "random":
                assert group[:5] == next_group[:5]
            for genes in next_group:
                assert all(v in domain for v, domain in zip(genes, evo.DOMAINS, strict=True))


def test_search_resume_and_equal_budget(tmp_path, monkeypatch):
    monkeypatch.setattr(evo, "ProcessPoolExecutor", ThreadPoolExecutor)
    monkeypatch.setattr(evo, "evaluate", lambda job: [evo.Result(10, 0, 0, 0, 0)])
    split = tmp_path / "split"
    full = tmp_path / "full"
    evo.run(split, 1, 2, False)
    evo.run(split, 1, 6, True)
    evo.run(full, 2, 6, False)
    for name in ("search.json", "validation.json"):
        assert (split / name).read_bytes() == (full / name).read_bytes()
    data = json.loads((full / "search.json").read_text())
    assert len(data["history"]) == 4 * 3 * 3
    assert data["completed"] == 4
    with pytest.raises(FileExistsError):
        evo.run(full, 1, 6, False)
    with pytest.raises(ValueError):
        evo.run(full, 1, 1, True)


def test_no_validation_or_reserved_seeds_used_for_training():
    assert len(evo.TRAIN) == 10
    assert len(evo.VALID) == 30
    assert {m for m, _ in evo.VALID}.isdisjoint(m for m, _ in evo.TRAIN)
    assert all(s < 9000 for _, s in evo.TRAIN + evo.VALID)


@pytest.mark.parametrize("suffix", ["", "_open", "_bottleneck", "_maze", "_rooms"])
def test_zero_weights_match_original_tick_for_tick(suffix):
    from mas_sandbox.runner.episode import EpisodeRunner

    scenario = evo.config(suffix)
    base = EpisodeRunner(scenario, 5011, ["frontier_memory_greedy"] * 3).run()
    adaptive = EpisodeRunner(scenario, 5011, [evo.POLICY] * 3).run()
    assert adaptive.checksums == base.checksums


def test_policy_weights_and_manifest_roundtrip():
    from mas_sandbox.policies import PolicyConfigError, make_policy

    params = dict(zip(evo.NAMES, (10, 4, 20, 3, 4), strict=True))
    assert make_policy(evo.POLICY, params).params == params
    for bad in (-1, 5, True):
        with pytest.raises(PolicyConfigError):
            make_policy(evo.POLICY, {"exploration_weight": bad})


def test_fixed_seed_and_weighted_frontiers():
    from mas_sandbox.runner.episode import EpisodeRunner

    def checksums(gain, cost):
        weights = {"exploration_weight": gain, "contention_weight": cost}
        return (
            EpisodeRunner(
                evo.config(""), 5000, [evo.POLICY] * 3, policy_params={evo.POLICY: weights}
            )
            .run()
            .checksums
        )

    assert checksums(4, 0) != checksums(0, 0)
    assert checksums(4, 4) == checksums(4, 4)
