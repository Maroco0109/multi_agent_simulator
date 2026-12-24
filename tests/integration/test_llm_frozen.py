"""Synthetic pilot: exercise both passes, masked selection, resource gates and replay."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from mas_sandbox.runner.cooperation_study import layout_hash
from mas_sandbox.scenarios.cooperation_maps import parse_world


@pytest.fixture
def pilot(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend("scripts")
    import llm_frozen as cli

    spec, state = parse_world(Path("configs/maps/cooperation_01.txt").read_text())
    panel = {
        key: dict(
            episode_id=key,
            layout_hash=layout_hash(spec, state),
            seed=spec.seed,
            seat="A",
            terrain="fixture",
        )
        for key in (f"demo-{n}" for n in range(8))
    }

    def allow_p(path, purpose):
        assert purpose == "pilot" and path == tmp_path / "sample"
        return panel

    class FakeModel:
        ids = [15, 16, 17, 18]
        mx = SimpleNamespace(clear_cache=lambda: None, get_peak_memory=lambda: 1234)
        loads = 0

        def __init__(self):
            type(self).loads += 1

        def count_tokens(self, text):
            return len(text)

        def infer(self, text):
            return list(text.encode()), [1.0, 3.0, 2.0, 100.0]

    monkeypatch.setattr(cli, "BASE", tmp_path)
    monkeypatch.setattr(cli, "load_panel", allow_p)
    monkeypatch.setattr(cli, "generate_world", lambda *_: (spec, state))
    monkeypatch.setattr(cli, "versions", lambda: {"fake": "0"})
    monkeypatch.setattr(cli, "provenance", lambda: {})
    monkeypatch.setattr(cli, "verify_files", lambda *_: None)
    monkeypatch.setattr(cli, "FrozenModel", FakeModel)
    monkeypatch.setattr(
        cli,
        "snapshot",
        lambda _: dict(model_ready=True, peak_rss_mib=1, pressure=1, swap_mib=0, free_mib=50000),
    )
    return cli


def test_pilot_reloads_replays_and_detects_corruption(pilot, tmp_path):
    pilot.main("sample", "record", False)
    assert pilot.FrozenModel.loads == 2
    out = tmp_path / "record"
    report = json.loads((out / "run.json").read_text())
    assert [report["probes"][n]["latency_s"]["n"] for n in ("1", "8")] == [1, 8]
    summary = report["summary"]
    assert summary["games"] == 8 and summary["timeout_s"] == 3 * summary["latency_s"]["p95"]
    assert report["reload_max_error"] == 0
    pilot.main("sample", "record", True)
    assert pilot.FrozenModel.loads == 3
    with pytest.raises(ValueError, match="existing"):
        pilot.main("sample", "record", False)
    path = out / "demo-0.json"
    row = json.loads(path.read_text())
    d = row["decisions"][0]
    assert d["label"] == 1 and d["probabilities"][3] == 0 and d["executed"]["goal"] == "GATHER"
    d["probabilities"][3] = 1
    path.write_text(json.dumps(row))
    with pytest.raises(ValueError, match="distribution"):
        pilot.main("sample", "record", True)


def test_monitor_blocks_busy_model_before_loading(pilot, monkeypatch, tmp_path):
    ready = pilot.snapshot(None)
    monkeypatch.setattr(pilot, "snapshot", lambda _: {**ready, "model_ready": False})
    with pytest.raises(RuntimeError, match="unavailable"):
        pilot.main("sample", "busy", False)
    assert not (tmp_path / "busy").exists()
    assert pilot.FrozenModel.loads == 0


def test_monitor_rechecks_after_start(pilot, monkeypatch, tmp_path):
    monitor = pilot.Monitor(tmp_path)
    ready = pilot.snapshot(None)
    monkeypatch.setattr(pilot, "snapshot", lambda _: {**ready, "swap_mib": 1024})
    with pytest.raises(RuntimeError, match="memory"):
        monitor.sample(force=True)


def test_no_choice_remains_in_denominator(pilot):
    games = [
        dict(seconds=1.0, decisions=[], ticks=1, reason="TIMEOUT"),
        dict(
            seconds=2.0,
            decisions=[dict(seconds=0.25, label=0, tokens=[1])],
            ticks=2,
            reason="DELIVERED",
        ),
    ]
    result = pilot.summarize(games)
    assert result["no_choice"] == 1 and result["games"] == 2
    assert result["simulation_s"]["p95"] == 1.75
    assert result["evaluation_s"]["p95"] == 1440 * 1.75 + 3600 * 0.25
