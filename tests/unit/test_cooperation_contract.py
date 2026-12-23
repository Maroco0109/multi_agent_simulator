"""CO-01 독립 설정과 판단 시점의 정보 경계."""

import json
import tomllib
from dataclasses import asdict, replace
from pathlib import Path

import pytest

from mas_sandbox.core.cooperation import PolicyInput, ReceivedMessage
from mas_sandbox.core.models import Position, TileType
from mas_sandbox.core.observation import TileView
from mas_sandbox.scenarios.config import ConfigError, load_scenario_config
from mas_sandbox.scenarios.cooperation import CooperationConfig, load_cooperation_config
from mas_sandbox.telemetry.cooperation import (
    DecisionKey,
    DecisionOutcome,
    DecisionRecord,
    TeamResult,
)

CONFIGS = Path(__file__).resolve().parents[2] / "configs"


def test_separate_loaders() -> None:
    path = CONFIGS / "cooperation.toml"
    assert load_cooperation_config(path) == CooperationConfig()
    assert tomllib.loads(path.read_text()) == {"cooperation": asdict(CooperationConfig())}
    with pytest.raises(ConfigError):
        load_scenario_config(path)
    with pytest.raises(ConfigError):
        load_cooperation_config(CONFIGS / "resource_race.toml")


@pytest.mark.parametrize(
    "entry",
    [
        "agents = 2",
        "vision_radius = true",
        "max_energy = 99",
        "message_ttl = 0",
        "supply_cells = 400",
        "width = 1.5",
        "seed = 42",
        "bid_ticks = -1",
        "lease_ticks =",
    ],
)
def test_bad_config(tmp_path: Path, entry: str) -> None:
    path = tmp_path / "bad.toml"
    path.write_text(f"[cooperation]\n{entry}")
    with pytest.raises(ConfigError):
        load_cooperation_config(path)


@pytest.fixture
def decision() -> DecisionRecord:
    view = PolicyInput(
        tick=4,
        agent_id="A",
        position=Position(1, 2),
        energy=97,
        tiles=(TileView(Position(1, 2), TileType.EMPTY),),
        peers=(),
        supplies=(),
        cargo=None,
        partner=None,
        memory=(),
        inbox=(ReceivedMessage("B", 1, "REQUEST", 2, 3, 4, 13, "cargo"),),
        role_rule="FIXED",
        assignment=None,
        messages_left=19,
        choices=("EXPLORE", "SUPPORT"),
    )
    return DecisionRecord(
        DecisionKey("run", "episode", 4, "A", 1), view, "REQUEST", "SUPPORT", "cargo"
    )


def test_decision_and_results_have_separate_keys(decision: DecisionRecord) -> None:
    data = json.loads(decision.to_json())
    assert data["schema"] == "cooperation.decision.v1"
    assert set(data["policy_input"]) == {
        "tick",
        "agent_id",
        "position",
        "energy",
        "tiles",
        "peers",
        "supplies",
        "cargo",
        "partner",
        "memory",
        "inbox",
        "role_rule",
        "assignment",
        "messages_left",
        "choices",
        "vision_radius",
    }
    assert data["policy_input"]["tiles"] == [{"position": [1, 2], "tile": "EMPTY"}]
    assert data["policy_input"]["inbox"][0]["sender"] == "B"
    outcome = DecisionOutcome(decision.key, 3, -3, 1, 0)
    assert asdict(outcome.key) == data["key"]
    team = TeamResult("run", "episode", "DELIVERED")
    assert team.success and not replace(team, reason="TIMEOUT").success
    assert (
        replace(decision, key=replace(decision.key, run_id="other")).policy_input
        == decision.policy_input
    )


@pytest.mark.parametrize("tick", [3, 13, 14])
def test_inbox_window(decision: DecisionRecord, tick: int) -> None:
    with pytest.raises(ValueError, match="수신"):
        replace(decision.policy_input, tick=tick)


def test_invalid_decision(decision: DecisionRecord) -> None:
    with pytest.raises(ValueError, match="수신"):
        replace(
            decision.policy_input, inbox=(replace(decision.policy_input.inbox[0], sent_tick=4),)
        )
    with pytest.raises(ValueError, match="관측"):
        replace(decision, key=replace(decision.key, agent_id="B"))
    with pytest.raises(ValueError, match="목표"):
        replace(decision, goal="REASSIGN")
