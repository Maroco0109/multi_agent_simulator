"""Public, synthetic tests. Do not read real I episodes, checkpoints, or MLX."""

import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from mas_sandbox.scenarios.cooperation import CooperationConfig
from mas_sandbox.scenarios.cooperation_maps import parse_world


@pytest.fixture
def pilot(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend("scripts")
    import llm_reward as mod
    import llm_reward_report as report
    from llm_carry_stats import STRATA

    base = tmp_path.resolve()
    spec, state = parse_world(Path("configs/maps/cooperation_01.txt").read_text())
    spec = replace(spec, rules=replace(spec.rules, max_ticks=8))
    panel = {
        f"L6-I{i:03}": dict(
            episode_id=f"L6-I{i:03}", layout_hash=str(i), terrain=terrain, seat=seat
        )
        for i, (terrain, seat) in enumerate(STRATA * 8, 1)
    }

    def world(config, panel, row):
        return spec, state, config, row["seat"]

    for module in (mod, report):
        monkeypatch.setattr(module, "BASE", base)
        monkeypatch.setattr(module, "world", world)
        monkeypatch.setattr(module, "load_panel", lambda: panel)
        monkeypatch.setattr(module, "load_cooperation_config", lambda _: CooperationConfig())

    def monitor(out):
        return SimpleNamespace(out=out, sample=lambda force=False: None, samples=[], start=0)

    monkeypatch.setattr(mod, "TrainingMonitor", monitor)
    monkeypatch.setattr(mod, "verify_parent", lambda: "fixture")
    monkeypatch.setattr(mod, "provenance", lambda: {})
    monkeypatch.setattr(
        mod,
        "PilotPolicy",
        lambda *args: SimpleNamespace(
            version="fixture",
            count_tokens=lambda _: 1,
            delta=lambda: 0,
            check_base=lambda: None,
            infer=lambda text: ([1], [0.0, 6.0, 0.0, 0.0]),
            mx=SimpleNamespace(get_peak_memory=lambda: 0),
        ),
    )
    monkeypatch.setattr(report, "snapshot", lambda _: {})
    monkeypatch.setattr(report, "guard", lambda *args: None)
    return mod


def test_recover_cargo_and_detect_goal_or_state_drift(pilot):
    row = pilot.load_panel()["L6-I001"]
    args = pilot.world(CooperationConfig(), None, row)
    model = pilot.PilotPolicy()
    group, _ = pilot.sequence.checked_group(model, pilot.TrainingMonitor(None), args, row, [])
    assert pilot.origin(args, group, model.count_tokens) == [2, 2]
    group["outcome"]["checksum"] = "invalid"
    with pytest.raises(ValueError, match="replay mismatch"):
        pilot.origin(args, group, model.count_tokens)
    group["outcome"]["goals"][0]["prompt_hash"] = "changed"
    with pytest.raises(ValueError, match="prompt"):
        pilot.origin(args, group, model.count_tokens)


@pytest.mark.parametrize("block,attempt", [(0, 1), (5, 1), (1, 0), (2, 100)])
def test_reject_unregistered_blocks_or_attempts(pilot, block, attempt):
    with pytest.raises(ValueError, match="block or attempt"):
        pilot.folder(block, attempt)


def test_fresh_collection_replay_and_tamper_detection(pilot, monkeypatch):
    import llm_reward_report as report

    monkeypatch.setattr(pilot, "SIZE", 3)
    pilot.run(1, 1, False)
    out = pilot.folder(1, 1)
    with pytest.raises(ValueError, match="missing or linked"):
        report.load_block(1, 1, pilot.load_panel())
    with pytest.raises(ValueError, match="existing"):
        pilot.run(1, 1, False)
    pilot.run(1, 1, True)
    groups = report.load_block(1, 1, pilot.load_panel())
    assert len(groups) == 3
    assert {g["seat"] for g in groups} == set("ABC")
    assert any(g["origin"] is None for g in groups)
    path = out / "L6-I001.json"
    data = pilot.read(path)
    data["origin"] = [7, 7]
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="recordings"):
        pilot.run(1, 1, True)
    with pytest.raises(ValueError, match="changed block"):
        report.load_block(1, 1, pilot.load_panel())


def test_aggregate_reuses_all_four_verified_blocks(pilot, monkeypatch):
    import llm_reward_report as report

    # Shorten the synthetic panel to one repetition of every stratum.
    monkeypatch.setattr(pilot, "SIZE", 3)
    monkeypatch.setattr(report, "COUNT", 12)
    attempts = [1] * 4
    for block in pilot.BLOCKS:
        pilot.run(block, 1, False)
        pilot.run(block, 1, True)
    report.run(attempts, False)
    report.run(attempts, True)
    path = pilot.BASE / "llm067-report-1-1-1-1/report.json"
    data = pilot.read(path)
    assert data["result"]["games"][0]["count"] == 12
    assert data["result"]["two"]["ranking"]["layouts"] == 12
    assert not data["result"]["decision"]["sufficient_coverage"]
    assert data["result"]["two"]["mixed"]["bfs"]["order_preserved"]
    with pytest.raises(ValueError, match="balanced"):
        report.policy_stats(data["result"]["policy"]["per_layout"][:-1])
    data["result"]["games"][0]["count"] = 0
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="report changed"):
        report.run(attempts, True)
