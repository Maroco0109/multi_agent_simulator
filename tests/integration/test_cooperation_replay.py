"""CO-05 정책 없는 재생과 버전·변조 검사."""

import json
from pathlib import Path

import pytest

from mas_sandbox.cli import main
from mas_sandbox.policies.cooperation import CooperationAgent
from mas_sandbox.scenarios.cooperation import CooperationConfig
from mas_sandbox.scenarios.cooperation_maps import generate_world, parse_world
from mas_sandbox.telemetry.recorder import record_cooperation
from mas_sandbox.telemetry.replay import CooperationMismatch, replay_cooperation

FIXED = Path(__file__).resolve().parents[2] / "configs/maps/cooperation_01.txt"


@pytest.mark.parametrize("group", list("ABCDEF"))
def test_rebuild_every_frame_without_policy(
    tmp_path: Path, group: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    spec, initial = parse_world(FIXED.read_text())
    path = tmp_path / "record"
    live = record_cooperation(path, spec, initial, CooperationConfig(), group, {7: ("B",)})

    def forbidden(*args: object) -> None:
        pytest.fail("policy called during replay")

    monkeypatch.setattr(CooperationAgent, "__call__", forbidden)
    monkeypatch.setattr(CooperationAgent, "__init__", forbidden)
    assert replay_cooperation(path) == live
    assert main(["replay", str(path)]) == 0
    if group == "E":
        assert live.frames[6].departures == ("B",)
        assert live.frames[-1].state.reason == "DELIVERED"


def test_generated_budget_and_timeout(tmp_path: Path) -> None:
    config = CooperationConfig(max_ticks=8, message_bytes=1)
    spec, initial = generate_world(config, 31, "rooms")
    live = record_cooperation(tmp_path / "new", spec, initial, config, "F")
    assert live.frames[-1].state.reason == "TIMEOUT"
    assert live == replay_cooperation(tmp_path / "new")


def test_departure_ends_before_actions(tmp_path: Path) -> None:
    spec, initial = parse_world(FIXED.read_text())
    path = tmp_path / "record"
    live = record_cooperation(path, spec, initial, CooperationConfig(), "E", {2: ("A", "C")})
    assert live.frames[-1].departures == ("A", "C")
    assert not live.frames[-1].decisions
    assert replay_cooperation(path) == live


@pytest.mark.parametrize(
    "edit", ["role", "order", "delivery", "action", "checksum", "truncate", "summary"]
)
def test_reject_changes(tmp_path: Path, edit: str) -> None:
    spec, initial = parse_world(FIXED.read_text())
    path = tmp_path / "record"
    record_cooperation(path, spec, initial, CooperationConfig(), "E")
    events = path / "events.jsonl"
    rows = [json.loads(line) for line in events.read_text().splitlines()]
    if edit == "role":
        rows[0]["seats"]["A"]["decision"]["role"] = "SCOUT"
    elif edit == "order":
        assert len(rows[0]["sent"]) == 2
        rows[0]["sent"].reverse()
    elif edit == "delivery":
        rows[1]["seats"]["C"]["received"].reverse()
    elif edit == "action":
        rows[0]["seats"]["A"]["decision"]["command"] = "WAIT"
    elif edit == "checksum":
        rows[-1]["state_checksum"] = "edited"
    elif edit == "truncate":
        rows.pop()
    else:
        (path / "summary.json").write_text("{}")
    events.write_text("".join(json.dumps(r) + "\n" for r in rows))
    with pytest.raises(CooperationMismatch):
        replay_cooperation(path)
    assert main(["replay", str(path)]) == 1


def test_cli_and_unknown_schema(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(FIXED.parents[2])
    path = tmp_path / "new"
    args = ["cooperate", "--depart", "B", "--at", "7", "--out", str(path)]
    assert main(args) == 0
    assert main(args) == 2
    assert main(["replay", str(path)]) == 0
    header = path / "cooperation.json"
    header.write_text('{"schema_version":"future"}')
    assert main(["replay", str(path)]) == 2


def test_cooperation_rejects_nonregular_event_file(tmp_path: Path) -> None:
    path = tmp_path / "new"
    spec, initial = parse_world(FIXED.read_text())
    record_cooperation(path, spec, initial, CooperationConfig(), "E")
    events = path / "events.jsonl"
    events.unlink()
    events.mkdir()
    assert main(["replay", str(path)]) == 2


def test_fixed_map_uses_configured_rules(tmp_path, monkeypatch):
    directory = tmp_path / "configs"
    (directory / "maps").mkdir(parents=True)
    (directory / "maps" / FIXED.name).write_text(FIXED.read_text())
    (directory / "cooperation.toml").write_text(
        "[cooperation]\nmax_ticks=1\ninitial_energy=35\nmax_energy=50\n"
        "energy_per_tick=2\nsupply_gain=5\nvision_radius=2\n"
    )
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "run"
    assert main(["cooperate", "--out", str(path)]) == 0
    run = replay_cooperation(path)
    assert len(run.frames) == 1
    assert run.frames[0].state.reason == "TIMEOUT"
    assert {view.energy for view in run.frames[0].views.values()} == {35}
    header = json.loads((path / "cooperation.json").read_text())
    for name, value in header["spec"]["rules"].items():
        assert value == header["config"][name]
