"""CO-01 freezes pre-cooperation behavior at develop 462d8b5.

E01 execution/results and SI/MM reconstruction are covered by test_e01_baseline,
test_si_demo and test_mm_demo. These independent golden values prevent changing
both the published fixture and its producer from silently redefining that baseline.
"""

import hashlib
import json
import tomllib
from pathlib import Path

import pytest

from mas_sandbox.runner import EpisodeRunner
from mas_sandbox.scenarios.config import load_scenario_config

ROOT = Path(__file__).resolve().parents[2]


def test_seed42_every_tick_matches_pre_cooperation_baseline() -> None:
    result = EpisodeRunner(
        load_scenario_config(ROOT / "configs/resource_race.toml"),
        42,
        ["greedy", "frontier_memory_greedy", "planner"],
    ).run()
    assert result.ticks_run == 160
    assert [agent.score for agent in result.agents] == [0, 70, 0]
    # Includes intermediate ticks, so a compensating final-state change cannot pass.
    assert hashlib.sha256("\n".join(result.checksums).encode()).hexdigest() == (
        "35c22785e2c8718995d465d1e40d43e929a2a98205eeb530976028229aa7182b"
    )


@pytest.mark.parametrize(
    ("relative", "expected"),
    [
        (
            "configs/experiments/e01_baseline.toml",
            "3bfd8aca1ca8330eb61ff1aba81fdfbff84bc5cc0739f6c5ca9c48419bc63f6d",
        ),
        (
            "docs/experiments/34-mm-demo.json",
            "4fc78697a0c4031b0afa47e9b273fcc12629622dd1f1d6c9906a544688c0ea1e",
        ),
        (
            "docs/demo/si07-data.js",
            "c07f5e6614d3a86943b00f1816756e92a623e22262979a4098a1ccdead94740d",
        ),
    ],
)
def test_published_baselines_remain_frozen(relative: str, expected: str) -> None:
    text = (ROOT / relative).read_text(encoding="utf-8")
    if relative.endswith(".toml"):
        data = tomllib.loads(text)
    elif relative.endswith(".js"):
        data = json.loads(text[text.index("{") :].rstrip().removesuffix(";"))
    else:
        data = json.loads(text)
    # Ignore formatting and object key order while retaining all published values.
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"))
    assert hashlib.sha256(canonical.encode()).hexdigest() == expected
