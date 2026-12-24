"""No model or private D panel is needed for the bias experiment contract."""

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from mas_sandbox.core.models import Direction, TileType
from mas_sandbox.policies.llm_carry import carry_prompt
from mas_sandbox.policies.llm_goal import Choice
from mas_sandbox.runner.llm_goal import simulate
from mas_sandbox.scenarios.cooperation import CooperationConfig
from mas_sandbox.scenarios.cooperation_maps import parse_world
from mas_sandbox.telemetry.cooperation_log import digest


@pytest.fixture
def bias(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import llm_bias

    return llm_bias


@pytest.fixture
def view():
    path = Path(__file__).resolve().parents[2] / "configs/maps/cooperation_01.txt"
    frames, _ = simulate(
        *parse_world(path.read_text()),
        CooperationConfig(),
        "A",
        lambda p: Choice(1 if 1 in p.labels else 0),
        count_tokens=len,
    )
    return frames[2].views["A"]


def test_map_and_helper_rotate_together_with_legal_moves(bias, view):
    from llm_bias_grid import rotated_view, variants

    pos = view.cargo.moved(Direction.E)
    view = replace(
        view,
        tiles=tuple(replace(t, tile=TileType.WALL) if t.position == pos else t for t in view.tiles),
    )
    assert carry_prompt(view).labels == (0, 2, 3)
    grid = dict(variants(view))
    assert len(grid) == 48
    assert grid[0, 0, 0] == carry_prompt(view)
    assert grid[1, 0, 0].text.endswith("Allowed 1:E 3:W 0:N\nDirection:")
    assert "Helper offset -1,0" in grid[1, 0, 0].text
    assert grid[1, 0, 0].labels == (0, 1, 3)
    assert grid[1, 2, 1].text.endswith("Allowed 1:W 2:N 3:E\nDirection:")
    assert grid[1, 2, 1].labels == (1, 2, 3)
    rotated = rotated_view(view, 1)
    assert any(
        t.position == view.cargo.moved(Direction.S) and t.tile == TileType.WALL
        for t in rotated.tiles
    )
    for _ in range(3):
        rotated = rotated_view(rotated, 1)
    assert carry_prompt(rotated) == carry_prompt(view)


def fake_data(bias, view):
    origin = carry_prompt(view)
    row = dict(
        episode_id="demo",
        branch=0,
        tick=view.tick,
        view=view,
        decision=dict(
            prompt_hash=digest(origin.text),
            logits=[0.0, 6.0, 0.0, 0.0],
            labels=list(origin.labels),
            label=1,
            tokens=[5],
            draw=0.5,
        ),
    )
    rows = [row, dict(row, branch=1)]
    prompts, grids = bias.build_grid(rows)
    predictions = {
        h: dict(prompt_hash=h, labels=list(p.labels), tokens=[5], logits=[0.0, 6.0, 0.0, 0.0])
        for h, p in prompts.items()
    }
    return rows, prompts, grids, predictions


def test_deduplication_preserves_cases_and_separates_compass_from_digit(bias, view):
    rows, prompts, grids, records = fake_data(bias, view)
    assert len(prompts) == 64
    result = bias.analyze("M3", rows, prompts, grids, records)
    assert result["cases"] == 2 and result["cells"] == 128
    assert result["verdict"] == "digit_1"
    assert result["primary"]["east"]["estimate_pp"] == pytest.approx(0)
    for h, record in records.items():
        menu = prompts[h].text.splitlines()[-2].split()[1:]
        east = next(int(pair[0]) for pair in menu if pair.endswith(":E"))
        record["logits"] = [6.0 if d == east else 0.0 for d in range(4)]
    assert bias.analyze("M1", rows, prompts, grids, records)["verdict"] == "east"


@pytest.mark.parametrize(
    "field,value",
    [
        ("tokens", [9]),
        ("logits", [0.0, 6.01, 0.0, 0.0]),
        ("labels", [1, 2]),
        ("prompt_hash", "wrong"),
    ],
)
def test_identity_or_mask_drift_is_rejected(bias, view, field, value):
    rows, prompts, grids, records = fake_data(bias, view)
    records[rows[0]["decision"]["prompt_hash"]][field] = value
    with pytest.raises(ValueError):
        bias.analyze("M3", rows, prompts, grids, records)


def test_unknown_missing_and_mismatched_inputs(bias, view):
    rows, prompts, grids, records = fake_data(bias, view)
    records.pop(next(iter(records)))
    with pytest.raises(ValueError, match="incomplete"):
        bias.analyze("M1", rows, prompts, grids, records)
    rows[0]["decision"]["prompt_hash"] = "unknown"
    with pytest.raises(ValueError, match="source"):
        bias.build_grid(rows)


def test_guard_and_run_identity_fail_before_loading_a_model(bias, monkeypatch, tmp_path):
    monkeypatch.setattr(bias, "BASE", tmp_path)
    monkeypatch.setattr(bias, "snapshot", lambda _: dict(pressure=2, swap_mib=0))
    monkeypatch.setattr(bias, "load_model", lambda _: pytest.fail())
    with pytest.raises(RuntimeError, match="memory"):
        bias.main("llm062-test", prepare=True)
    with pytest.raises(ValueError, match="invalid"):
        bias.main("../escape")
    assert not list(tmp_path.iterdir())


def test_run_and_offline_check_with_stub_model(bias, view, monkeypatch, tmp_path):
    rows, prompts, grids, _ = fake_data(bias, view)
    monkeypatch.setattr(bias, "BASE", tmp_path)
    monkeypatch.setattr(bias, "dataset", lambda _: (rows, prompts, grids))
    monkeypatch.setattr(bias, "verify_parent", lambda: bias.ADAPTER)
    monkeypatch.setattr(
        bias,
        "TrainingMonitor",
        lambda _: SimpleNamespace(sample=lambda **kw: None, start=bias.monotonic(), samples=[]),
    )
    monkeypatch.setattr(
        bias, "snapshot", lambda _: dict(pressure=1, free_mib=99999, swap_mib=0, peak_rss_mib=30)
    )
    monkeypatch.setattr(bias, "release", lambda _: None)
    calls = []

    def load(name):
        calls.append(name)
        return SimpleNamespace(
            mx=SimpleNamespace(get_peak_memory=lambda: 1),
            infer=lambda text: ([5], [0.0, 6.0, 0.0, 0.0]),
            delta=lambda: 0,
            check_base=lambda: None,
        )

    monkeypatch.setattr(bias, "load_model", load)
    bias.main("llm062-demo")
    assert calls == ["M3", "M3", "M1", "M1"]
    monkeypatch.setattr(bias, "load_model", lambda _: pytest.fail())
    bias.main("llm062-demo", check=True)
    with pytest.raises(ValueError, match="existing"):
        bias.main("llm062-demo")
    path = tmp_path / "llm062-demo" / "M3.json"
    path.write_text("{}")
    with pytest.raises(ValueError, match="outputs"):
        bias.main("llm062-demo", check=True)
