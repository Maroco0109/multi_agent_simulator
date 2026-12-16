"""Independent checks for paired analysis and discovery censoring."""

import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "e01b_metrics", Path(__file__).resolve().parents[2] / "scripts/e01b_metrics.py"
)
assert spec is not None and spec.loader is not None
metrics = importlib.util.module_from_spec(spec)
spec.loader.exec_module(metrics)


def test_paired_sign_and_ties():
    result = metrics.paired({1: 0, 2: 3, 3: 4}, {1: 2, 2: 1, 3: 4})
    assert result["mean_difference"] == 0
    assert metrics.paired({1: 0, 2: 0}, {1: 2, 2: 2})["bootstrap_95"] == [2, 2]
    assert (result["wins"], result["ties"], result["losses"]) == (1, 1, 1)
    assert result["sign_test_p"] == 1
    assert metrics.paired({1: 0, 2: 0, 3: 0}, {1: 1, 2: 1, 3: 1})["sign_test_p"] == 0.25


def test_paired_rejects_different_seeds():
    with pytest.raises(ValueError, match="seed"):
        metrics.paired({1: 0}, {2: 0})


def test_discovery_includes_boundary_excludes_inactive_and_missing():
    def event(tick, x, latency=100):
        return {
            "tick": tick,
            "agents": [{"agent_id": "a", "position_before": [x, 0], "latency_ns": latency}],
        }

    assert metrics.discovery(["....E"], 1, [event(1, 0), event(2, 3), event(3, 4)]) == {"a": 2}
    assert metrics.discovery(["....E"], 1, [event(1, 0), event(2, 4, None)]) == {}
