"""CO-07. Exercise the runner on development data and audit published results offline."""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from mas_sandbox.runner.cooperation_study import Case, layouts
from mas_sandbox.scenarios.cooperation import CooperationConfig

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def runner(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import cooperation_final

    return cooperation_final


def test_eval_resume_and_isolation(runner, tmp_path):
    config = CooperationConfig(max_ticks=5)
    layout = layouts(config)[0]
    case = Case(layout, "B", False)
    path = tmp_path / case.key
    row, timing = runner.evaluate(path, case, config)
    assert row["ticks"] == len(timing["tick"]) == 5
    assert row["decisions"] == sum(len(timing[k]) for k in "ABC")
    assert set(p.name for p in path.iterdir()) == {
        "cooperation.json",
        "summary.json",
        "events.jsonl",
    }
    assert runner.evaluate(path, case, config)[0] == row
    with pytest.raises(ValueError, match="metadata mismatch"):
        runner.evaluate(path, replace(case, group="E"), config)
    with pytest.raises(ValueError, match="initial state drift"):
        runner.evaluate(path, replace(case, layout=replace(layout, layout_hash="changed")), config)


def test_changed_freeze_refused_before_evaluation(runner, monkeypatch, tmp_path):
    bad = tmp_path / "freeze.json"
    bad.write_text("{}")
    monkeypatch.setattr(runner, "FREEZE", bad)
    monkeypatch.setattr(runner, "layouts", lambda *a, **kw: ())
    with pytest.raises(ValueError, match="freeze mismatch"):
        runner.locked_inputs()


def test_resume_from_different_run_refused(runner, monkeypatch, tmp_path):
    monkeypatch.setattr(runner, "locked_inputs", lambda: (CooperationConfig(), ()))
    monkeypatch.setattr(
        runner, "resources", lambda out: dict(pressure=None, swap_mib=None, free_mib=40000)
    )
    (tmp_path / "evaluation.json").write_text('{"split":"development"}')
    with pytest.raises(ValueError, match="version mismatch"):
        runner.main(tmp_path)


def test_published_statistics_rebuilt_without_simulation(runner, monkeypatch):
    import cooperation_report as report

    def forbid(*args, **kwargs):
        pytest.fail("report must not play any episodes")

    monkeypatch.setattr(runner, "evaluate", forbid)
    base = ROOT / "docs/experiments"
    result = report.rebuild(base / "42-co07-episodes.csv", base / "42-co07-profile.json")
    assert result == json.loads((base / "42-co07-summary.json").read_text())
    assert result["overall"]["episodes"] == 720
    assert all(item["episodes"] == 60 for item in result["group_condition"].values())
    assert result["condition"]["normal"]["totals"]["departure_injected"] == 0
    primary = result["primary"]
    assert sum(primary[k] for k in ("wins", "ties", "losses")) == 60


def test_reject_bad_counts_and_label(runner):
    import cooperation_report as report

    base = dict(
        success="0",
        reason="TIMEOUT",
        sent="2",
        rejected="1",
        proposed="3",
        received="4",
        eligible_deliveries="4",
        scheduled_seat="",
        departure_injected="0",
        reassignment_delay="",
        recovery_success="",
    )
    assert report.parse_row(base)["recovery_success"] is None
    for patch in (
        dict(success="1"),
        dict(received="5"),
        dict(departure_injected="1"),
        dict(reassignment_delay="1"),
        dict(sent="0"),
    ):
        with pytest.raises(ValueError):
            report.parse_row(base | patch)
