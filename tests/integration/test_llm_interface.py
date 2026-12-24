from dataclasses import replace
from pathlib import Path

import pytest

from mas_sandbox.core.communication import RadioState
from mas_sandbox.core.cooperation import ReceivedMessage
from mas_sandbox.core.models import Position, TileType
from mas_sandbox.policies.llm_goal import Choice, GoalAgent
from mas_sandbox.runner.cooperation import advance, make_team
from mas_sandbox.runner.llm_goal import simulate
from mas_sandbox.scenarios.cooperation import CooperationConfig
from mas_sandbox.scenarios.cooperation_maps import parse_world
from mas_sandbox.telemetry.recorder import record_cooperation
from mas_sandbox.telemetry.replay import replay_cooperation

ROOT = Path(__file__).resolve().parents[2]
CONFIG = CooperationConfig()


@pytest.fixture
def world():
    return parse_world((ROOT / "configs/maps/cooperation_01.txt").read_text())


@pytest.mark.parametrize("seat", ["A", "B", "C"])
def test_bypass_matches_policy_free_replay_including_departure(tmp_path, world, seat):
    path = tmp_path / "record"
    schedule = {3: ("A",)}
    record_cooperation(path, *world, CONFIG, "B", schedule)
    frames, agent = simulate(*world, CONFIG, seat, None, schedule=schedule)
    assert frames == replay_cooperation(path).frames
    if seat == "A":
        assert agent.held is None
        assert sum(agent.visits.values()) == 2


def test_control_only_changes_designated_goal(world):
    baseline, _ = simulate(*world, CONFIG, "A", None)
    mock, agent = simulate(*world, CONFIG, "A", lambda _: Choice(0), schedule={2: ("A",)})
    assert baseline[0].decisions["A"].goal != mock[0].decisions["A"].goal == "EXPLORE"
    assert baseline[0].decisions["A"].messages == mock[0].decisions["A"].messages
    for seat in "BC":
        assert baseline[0].decisions[seat] == mock[0].decisions[seat]
    assert agent.held is None
    with pytest.raises(ValueError, match="seat"):
        simulate(*world, CONFIG, "AB", None)


def test_hidden_map_seed_future_departures_and_private_inbox_do_not_leak(world):
    spec, state = world
    tiles = [list(row) for row in spec.grid.tiles]
    tiles[1][8] = TileType.WALL
    hidden = replace(spec, seed=spec.seed + 1, grid=replace(spec.grid, tiles=tiles))
    _, baseline = simulate(spec, state, CONFIG, "A", lambda _: Choice(0))
    _, variant = simulate(hidden, state, CONFIG, "A", lambda _: Choice(0), schedule={2: ("C",)})
    assert variant.opportunities[0].prompt == baseline.opportunities[0].prompt

    def choice_with_private_message(target):
        team, limits = make_team("B", CONFIG, spec.seed)
        agent = GoalAgent(spec.seed, CONFIG.bid_ticks, CONFIG.lease_ticks, lambda _: Choice(0))
        team["A"] = agent
        private = ReceivedMessage("C", 7, "DISCOVERY", 1, 1, 2, 9, target)
        radio = RadioState(tick=1, boxes=(("B", (private,)),))
        frame = advance(spec, replace(state, tick=1), radio, team, limits)
        assert frame.views["B"].inbox and not frame.views["A"].inbox
        return agent.opportunities[0].prompt

    assert choice_with_private_message(Position(5, 2)) == choice_with_private_message(
        Position(6, 1)
    )


def test_replay_checks_saved_label_prompt_and_executed_action(world, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import llm_interface as cli

    args = *world, CONFIG, "A", "example", "mock"
    saved = cli.trace(*args)
    cli.replay(*args, saved)
    for field in ("prompt_hash", "proposed"):
        edited = cli.trace(*args)
        edited["choices"][0][field] = None
        with pytest.raises(ValueError):
            cli.replay(*args, edited)
    saved["ticks"][0]["executed"]["command"] = "edited"
    with pytest.raises(ValueError, match="mismatch"):
        cli.replay(*args, saved)
