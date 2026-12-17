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
