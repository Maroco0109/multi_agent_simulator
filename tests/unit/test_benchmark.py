import runpy

import pytest

from mas_sandbox.rl.environment import ACTIONS
from mas_sandbox.rl.evolution import config
from mas_sandbox.runner.episode import EpisodeRunner

bench = runpy.run_path("scripts/benchmark.py")


def test_caps_include_boundary_and_preserve_early_rewards():
    trace = [({}, 0, 0.08)] * 99 + [({}, 40, 0.1), ({}, 50, 0.101)]
    assert bench["metrics"](trace) == dict(
        score=90, ticks=101, seconds=0.101, step_score=40, time_score=40
    )
    assert bench["metrics"]([({}, 30, 0.02)])["step_score"] == 30


def test_benchmark_matches_runner_and_rejects_changed_logs():
    result, trace = bench["play"]("loop", 42, "planner", {})
    reference = EpisodeRunner(config("_loop"), 42, ["planner"] * 3).run()
    assert result["score"] == sum(a.score for a in reference.agents)
    row = dict(method="planner", train=0, scenario="loop", seed=42, **result)
    steps = [
        ({k: ACTIONS.index(v) for k, v in actions.items()}, points, t)
        for actions, points, t in trace
    ]
    log = ["planner", 0, "loop", 42, steps]
    bench["verify_episode"](row, log)
    with pytest.raises(ValueError, match="incomplete"):
        bench["verify_episode"](row, [*log[:4], steps[:-1]])
    with pytest.raises(ValueError, match="episode mismatch"):
        bench["verify_episode"]({**row, "score": -1}, log)
    steps[0][0]["agent_01"] = -1
    with pytest.raises(ValueError, match="invalid replay action"):
        bench["verify_episode"](row, log)


@pytest.mark.parametrize("field,bad", [(1, False), (1, 0.0), (2, False)])
def test_verify_rejects_mistyped_tick_data(field, bad):
    import csv
    import json
    from pathlib import Path

    with Path("docs/demo/actions.jsonl").open() as f:
        trace = json.loads(next(f))
    with Path("docs/experiments/09-scores.csv").open() as f:
        row = next(csv.DictReader(f))
    bench["verify_episode"](row, trace)
    trace[4][0][field] = bad
    with pytest.raises(ValueError):
        bench["verify_episode"](row, trace)


def test_manifest_rejects_changed_rules_with_same_map():
    manifest = bench["world_manifest"]()
    bench["check_worlds"](manifest)
    manifest["scenarios"]["loop"]["energy"]["initial"] -= 1
    with pytest.raises(ValueError, match="scenario"):
        bench["check_worlds"](manifest)
    with pytest.warns(UserWarning, match="legacy"):
        bench["check_worlds"]({"maps": manifest["maps"]})


def test_ppo_training_conditions_are_checked():
    settings = config("")
    saved = {
        "spec": {
            "seed": 11,
            "shaped": True,
            "map": settings.map_sha256,
            "scenario": settings.to_dict(),
        },
        "ticks": 100100,
    }
    saved["spec"]["contract"] = bench["ppo_contract"]()
    bench["check_actor"](saved, 11)
    saved["spec"]["scenario"]["score"]["loot"] += 1
    with pytest.raises(ValueError, match="checkpoint"):
        bench["check_actor"](saved, 11)
    del saved["spec"]["scenario"]
    del saved["spec"]["contract"]
    with pytest.warns(UserWarning, match="legacy"):
        bench["check_actor"](saved, 11)
